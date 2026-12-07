import { type ChangeEvent, type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { PublicCategory, PublicConfig, Receipt, ReportCreated } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { MapPicker } from "../components/MapPicker";
import { useAsync } from "../components/useAsync";
import { ANONYMITY_COPY, ANONYMITY_LIMITS, EMERGENCY_COPY } from "../lib/copy";
import { formatBytes } from "../lib/format";
import type { ReceiptState } from "./ReceiptPage";
import { buildPayload, type Errors, initialWizardState, STEPS, validateFiles, validateStep, type WizardState } from "./wizard";

function FieldError({ id, message }: { id: string; message?: string }) {
  if (!message) return null;
  return (
    <p id={id} className="mt-1 text-sm font-semibold text-red-800">
      {message}
    </p>
  );
}

function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `rw-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export function ReportWizard() {
  const navigate = useNavigate();
  const config = useAsync(
    () =>
      Promise.all([
        api<PublicConfig>("/api/v1/public/config"),
        api<PublicCategory[]>("/api/v1/public/categories"),
      ]),
    [],
  );
  const [step, setStep] = useState(0);
  const [state, setState] = useState<WizardState>(initialWizardState);
  const [errors, setErrors] = useState<Errors>({});
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState("");
  const [geoMessage, setGeoMessage] = useState("");
  const idempotencyKey = useRef(newIdempotencyKey());
  const heading = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    heading.current?.focus();
  }, [step]);

  const previews = useMemo(() => state.files.map((f) => ({ file: f, url: URL.createObjectURL(f) })), [state.files]);
  useEffect(() => () => previews.forEach((p) => URL.revokeObjectURL(p.url)), [previews]);

  if (config.loading) return <Loading />;
  if (config.error || !config.data) return <ErrorMessage error={config.error} title="The reporting form could not load" />;
  const [cfg, categories] = config.data;

  const update = (patch: Partial<WizardState>) => setState((s) => ({ ...s, ...patch }));
  const describedBy = (key: string, hint?: string) =>
    [hint, errors[key] ? `${key}-error` : null].filter(Boolean).join(" ") || undefined;

  function next(event?: FormEvent) {
    event?.preventDefault();
    const found = validateStep(step, state);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      const first = Object.keys(found)[0];
      document.querySelector<HTMLElement>(`[data-field="${first}"]`)?.focus();
      return;
    }
    setStep((s) => Math.min(s + 1, STEPS.length - 1));
  }

  function back() {
    setErrors({});
    setStep((s) => Math.max(0, s - 1));
  }

  function useDeviceLocation() {
    if (!navigator.geolocation) {
      setGeoMessage("Location is not available on this device. Use the map or another option.");
      return;
    }
    setGeoMessage("Requesting your location…");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        update({
          locationMethod: "device",
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy: pos.coords.accuracy,
        });
        setGeoMessage("Location added. You can adjust it by selecting a point on the map.");
      },
      () => setGeoMessage("We couldn’t get your location. Use the map, enter an address, or choose “I don’t know”."),
      { enableHighAccuracy: true, timeout: 10000 },
    );
  }

  function onFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    const problem = validateFiles(files, state.files.length, {
      maxFiles: cfg.max_evidence,
      maxBytes: cfg.max_upload_bytes,
      types: cfg.accepted_types,
    });
    setErrors(problem ? { files: problem } : {});
    if (!problem) update({ files: [...state.files, ...files] });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = validateStep(5, state);
    setErrors(found);
    if (Object.keys(found).length) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      setProgress("Sending report…");
      const created = await api<ReportCreated>("/api/v1/public/reports", {
        body: buildPayload(state, cfg.privacy_notice_version),
        headers: { "Idempotency-Key": idempotencyKey.current },
      });
      const warnings: string[] = [];
      for (const [index, file] of state.files.entries()) {
        setProgress(`Uploading photo ${index + 1} of ${state.files.length}…`);
        const form = new FormData();
        form.append("file", file, file.name);
        try {
          await api(`/api/v1/public/reports/${created.reference}/evidence`, {
            form,
            headers: { "X-Upload-Token": created.upload_token },
          });
        } catch (err) {
          warnings.push(`${file.name}: ${err instanceof ApiError ? err.message : "upload failed"}`);
        }
      }
      setProgress("Finishing…");
      const receipt = await api<Receipt>(`/api/v1/public/reports/${created.reference}/submit`, {
        method: "POST",
        headers: { "X-Upload-Token": created.upload_token },
      });
      const receiptState: ReceiptState = { receipt, receiptToken: created.receipt_token, uploadWarnings: warnings };
      navigate("/receipt", { state: receiptState });
    } catch (err) {
      setSubmitError(err);
      setProgress("");
    } finally {
      setSubmitting(false);
    }
  }

  const categoryLabel = state.helpMeClassify
    ? "Help me choose (staff will classify)"
    : categories.find((c) => c.key === state.categoryKey)?.label ?? "—";
  const locationSummary = {
    device: "Device location",
    map_pin: "Map pin",
    address_text: `Address: ${state.addressText}`,
    unknown: "Location not known",
  }[state.locationMethod ?? "unknown"];

  return (
    <div className="space-y-4">
      <nav aria-label="Report progress">
        <p className="text-sm text-slate-700">
          Step {step + 1} of {STEPS.length}
        </p>
        <ol className="mt-1 flex gap-1" aria-hidden="true">
          {STEPS.map((name, i) => (
            <li key={name} className={`h-2 flex-1 rounded ${i <= step ? "bg-brand-700" : "bg-slate-300"}`} />
          ))}
        </ol>
      </nav>
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold">
        {step === 0 ? "Report a road-safety or curbside concern" : STEPS[step]}
      </h1>

      {step === 0 && (
        <form onSubmit={next} className="space-y-4" noValidate>
          <div className="card space-y-2">
            <p>
              Use this form to tell {cfg.tenant.name} about a non-emergency road-use concern, such as a blocked curb
              ramp, an obstructed fire route, or an unsafe school drop-off area. Staff review each report. Reports are
              not verified incidents and do not lead to automatic action.
            </p>
            <p className="font-semibold">{ANONYMITY_COPY}</p>
          </div>
          <div role="alert" className="rounded-md border-2 border-red-700 bg-red-50 p-4 text-red-950" data-testid="emergency-notice">
            <p className="text-lg font-bold">Emergency? Call 911.</p>
            <p>{EMERGENCY_COPY}</p>
          </div>
          <fieldset className="card" aria-describedby={describedBy("immediateDanger")}>
            <legend className="label px-1">Is anyone in immediate danger right now?</legend>
            {[
              { value: true, label: "Yes" },
              { value: false, label: "No" },
            ].map((option, i) => (
              <label key={option.label} className="mt-2 flex min-h-[44px] items-center gap-3">
                <input
                  type="radio"
                  name="danger"
                  className="h-5 w-5"
                  data-field={i === 0 ? "immediateDanger" : undefined}
                  checked={state.immediateDanger === option.value}
                  onChange={() => update({ immediateDanger: option.value })}
                />
                {option.label}
              </label>
            ))}
            <FieldError id="immediateDanger-error" message={errors.immediateDanger} />
          </fieldset>
          {state.immediateDanger === true ? (
            <div className="rounded-md border-2 border-red-700 bg-white p-4" role="status">
              <p className="text-lg font-bold">Please call 911 now.</p>
              <p>This form cannot request emergency help and does not dispatch anyone. Do not submit it for emergencies.</p>
              <a className="btn-danger mt-3" href="tel:911">
                Call 911
              </a>
            </div>
          ) : (
            <button className="btn-primary w-full sm:w-auto">Start a report</button>
          )}
        </form>
      )}

      {step === 1 && (
        <form onSubmit={next} className="space-y-4" noValidate>
          <fieldset className="card space-y-2" aria-describedby={describedBy("category")}>
            <legend className="label px-1">What kind of concern is it?</legend>
            {categories.map((c, i) => (
              <label key={c.key} className="flex min-h-[44px] items-start gap-3">
                <input
                  type="radio"
                  name="category"
                  className="mt-1 h-5 w-5"
                  data-field={i === 0 ? "category" : undefined}
                  checked={!state.helpMeClassify && state.categoryKey === c.key}
                  onChange={() => update({ categoryKey: c.key, helpMeClassify: false })}
                />
                <span>
                  <span className="font-medium">{c.label}</span>
                  {c.examples && <span className="block text-sm text-slate-700">{c.examples}</span>}
                </span>
              </label>
            ))}
            <label className="flex min-h-[44px] items-start gap-3">
              <input
                type="radio"
                name="category"
                className="mt-1 h-5 w-5"
                checked={state.helpMeClassify}
                onChange={() => update({ categoryKey: "", helpMeClassify: true })}
              />
              <span className="font-medium">Help me choose – I’m not sure</span>
            </label>
            <FieldError id="category-error" message={errors.category} />
          </fieldset>
          <div className="card">
            <label htmlFor="description" className="label">
              Describe what you saw
            </label>
            <p id="description-hint" className="hint">
              Describe the situation, not people. Please don’t include names, phone numbers or other personal details.
            </p>
            <textarea
              id="description"
              data-field="description"
              className="input min-h-[120px]"
              maxLength={2000}
              value={state.description}
              aria-invalid={Boolean(errors.description)}
              aria-describedby={describedBy("description", "description-hint")}
              onChange={(e) => update({ description: e.target.value })}
            />
            <p className="hint">{state.description.length}/2000 characters</p>
            <FieldError id="description-error" message={errors.description} />
          </div>
          <div className="card">
            <label htmlFor="incident-time" className="label">
              When did you see it? (optional)
            </label>
            <input
              id="incident-time"
              data-field="incidentTime"
              type="datetime-local"
              className="input"
              value={state.incidentTime}
              aria-describedby={describedBy("incidentTime")}
              onChange={(e) => update({ incidentTime: e.target.value })}
            />
            <FieldError id="incidentTime-error" message={errors.incidentTime} />
          </div>
          <StepButtons onBack={back} />
        </form>
      )}

      {step === 2 && (
        <form onSubmit={next} className="space-y-4" noValidate>
          <div className="card space-y-3">
            <p>Choose how to share the location. Precise locations are only visible to authorized staff.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn-secondary" onClick={useDeviceLocation}>
                Use my current location
              </button>
              <button
                type="button"
                className="btn-secondary"
                aria-pressed={state.locationMethod === "address_text"}
                onClick={() => update({ locationMethod: "address_text" })}
              >
                Enter an address or intersection
              </button>
              <button
                type="button"
                data-field="location"
                className="btn-secondary"
                aria-pressed={state.locationMethod === "unknown"}
                onClick={() => update({ locationMethod: "unknown", latitude: null, longitude: null, accuracy: null })}
              >
                I don’t know the location
              </button>
            </div>
            <p aria-live="polite" className="text-sm">
              {geoMessage}
            </p>
            <p className="text-sm font-semibold" id="map-hint">
              Or select a point on the map:
            </p>
            <MapPicker
              value={state.latitude !== null && state.longitude !== null ? { latitude: state.latitude, longitude: state.longitude } : null}
              onChange={(lat, lng) => update({ locationMethod: "map_pin", latitude: lat, longitude: lng, accuracy: null })}
              tileUrl={cfg.map_tile_url}
              attribution={cfg.map_attribution}
            />
            <details>
              <summary className="cursor-pointer text-sm underline">Enter coordinates instead (keyboard-friendly)</summary>
              <div className="mt-2 grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="lat" className="label">
                    Latitude
                  </label>
                  <input
                    id="lat"
                    inputMode="decimal"
                    className="input"
                    value={state.latitude ?? ""}
                    onChange={(e) => {
                      const v = Number.parseFloat(e.target.value);
                      update({ locationMethod: "map_pin", latitude: Number.isFinite(v) ? v : null });
                    }}
                  />
                </div>
                <div>
                  <label htmlFor="lng" className="label">
                    Longitude
                  </label>
                  <input
                    id="lng"
                    inputMode="decimal"
                    className="input"
                    value={state.longitude ?? ""}
                    onChange={(e) => {
                      const v = Number.parseFloat(e.target.value);
                      update({ locationMethod: "map_pin", longitude: Number.isFinite(v) ? v : null });
                    }}
                  />
                </div>
              </div>
            </details>
            {state.locationMethod === "address_text" && (
              <div>
                <label htmlFor="address" className="label">
                  Nearby address or intersection
                </label>
                <input
                  id="address"
                  data-field="addressText"
                  className="input"
                  maxLength={300}
                  value={state.addressText}
                  aria-describedby={describedBy("addressText")}
                  onChange={(e) => update({ addressText: e.target.value })}
                />
                <FieldError id="addressText-error" message={errors.addressText} />
              </div>
            )}
            <p className="text-sm" aria-live="polite" data-testid="location-summary">
              Selected: {state.locationMethod ? locationSummary : "nothing yet"}
              {state.latitude !== null && state.longitude !== null && state.locationMethod !== "address_text"
                ? ` (${state.latitude.toFixed(5)}, ${state.longitude.toFixed(5)})`
                : ""}
            </p>
            <FieldError id="location-error" message={errors.location} />
          </div>
          <StepButtons onBack={back} />
        </form>
      )}

      {step === 3 && (
        <form onSubmit={next} className="space-y-4" noValidate>
          <div className="card space-y-3">
            <p>
              Photos are optional but help staff review the concern. Up to {cfg.max_evidence} JPEG or PNG photos,{" "}
              {formatBytes(cfg.max_upload_bytes)} each. Location and camera details embedded in photos are removed
              when stored. Try to avoid capturing faces.
            </p>
            <label htmlFor="files" className="btn-secondary cursor-pointer">
              Add photos
            </label>
            <input
              id="files"
              data-field="files"
              type="file"
              accept={cfg.accepted_types.join(",")}
              multiple
              className="sr-only"
              aria-describedby={describedBy("files")}
              onChange={onFiles}
            />
            <FieldError id="files-error" message={errors.files} />
            {previews.length > 0 && (
              <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3" aria-label="Selected photos">
                {previews.map(({ file, url }, index) => (
                  <li key={url} className="space-y-1">
                    <img src={url} alt={`Selected upload ${index + 1}: ${file.name}`} className="h-28 w-full rounded object-cover" />
                    <p className="truncate text-xs">{file.name}</p>
                    <button
                      type="button"
                      className="btn-secondary w-full"
                      onClick={() => update({ files: state.files.filter((_, i) => i !== index) })}
                    >
                      Remove<span className="sr-only"> {file.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <StepButtons onBack={back} nextLabel={state.files.length ? "Continue" : "Continue without photos"} />
        </form>
      )}

      {step === 4 && (
        <form onSubmit={next} className="space-y-4" noValidate>
          <fieldset className="card space-y-2">
            <legend className="label px-1">Do you want to share contact details?</legend>
            <p className="font-semibold">{ANONYMITY_COPY}</p>
            <p className="text-sm">{ANONYMITY_LIMITS}</p>
            <label className="flex min-h-[44px] items-center gap-3">
              <input
                type="radio"
                name="mode"
                className="h-5 w-5"
                checked={state.reporterMode === "anonymous"}
                onChange={() => update({ reporterMode: "anonymous", contactValue: "", contactConsent: false })}
              />
              Submit without identity (default)
            </label>
            <label className="flex min-h-[44px] items-center gap-3">
              <input
                type="radio"
                name="mode"
                className="h-5 w-5"
                checked={state.reporterMode === "contact"}
                onChange={() => update({ reporterMode: "contact" })}
              />
              Share contact details so staff can ask follow-up questions
            </label>
          </fieldset>
          {state.reporterMode === "contact" && (
            <div className="card space-y-3">
              <div>
                <label htmlFor="contact-type" className="label">
                  Contact method
                </label>
                <select
                  id="contact-type"
                  className="input"
                  value={state.contactType}
                  onChange={(e) => update({ contactType: e.target.value as "email" | "phone" })}
                >
                  <option value="email">Email</option>
                  <option value="phone">Phone</option>
                </select>
              </div>
              <div>
                <label htmlFor="contact-value" className="label">
                  {state.contactType === "email" ? "Email address" : "Phone number"}
                </label>
                <input
                  id="contact-value"
                  data-field="contactValue"
                  className="input"
                  type={state.contactType === "email" ? "email" : "tel"}
                  autoComplete={state.contactType === "email" ? "email" : "tel"}
                  value={state.contactValue}
                  aria-describedby={describedBy("contactValue", "contact-hint")}
                  onChange={(e) => update({ contactValue: e.target.value })}
                />
                <p id="contact-hint" className="hint">
                  Stored separately from your report and visible only to staff with a specific permission.
                </p>
                <FieldError id="contactValue-error" message={errors.contactValue} />
              </div>
              <label className="flex items-start gap-3">
                <input
                  type="checkbox"
                  data-field="contactConsent"
                  className="mt-1 h-5 w-5"
                  checked={state.contactConsent}
                  aria-describedby={describedBy("contactConsent")}
                  onChange={(e) => update({ contactConsent: e.target.checked })}
                />
                <span>I agree that staff may store and use these details only to follow up about this report.</span>
              </label>
              <FieldError id="contactConsent-error" message={errors.contactConsent} />
            </div>
          )}
          <StepButtons onBack={back} />
        </form>
      )}

      {step === 5 && (
        <form onSubmit={submit} className="space-y-4" noValidate>
          <div className="card">
            <dl className="space-y-2">
              <SummaryRow label="Category" value={categoryLabel} onEdit={() => setStep(1)} />
              <SummaryRow label="Description" value={state.description} onEdit={() => setStep(1)} />
              <SummaryRow
                label="When"
                value={state.incidentTime ? new Date(state.incidentTime).toLocaleString() : "Not provided"}
                onEdit={() => setStep(1)}
              />
              <SummaryRow label="Location" value={locationSummary} onEdit={() => setStep(2)} />
              <SummaryRow label="Photos" value={`${state.files.length} selected`} onEdit={() => setStep(3)} />
              <SummaryRow
                label="Identity"
                value={state.reporterMode === "anonymous" ? "Submitted without identity" : `Contact by ${state.contactType}`}
                onEdit={() => setStep(4)}
              />
            </dl>
          </div>
          <div className="card space-y-2">
            <h2 className="font-semibold">Privacy notice ({cfg.privacy_notice_version})</h2>
            <p className="text-sm">{cfg.privacy_notice}</p>
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                data-field="acknowledged"
                className="mt-1 h-5 w-5"
                checked={state.acknowledged}
                aria-describedby={describedBy("acknowledged")}
                onChange={(e) => update({ acknowledged: e.target.checked })}
              />
              <span>I have read the privacy notice. I understand this is not an emergency service.</span>
            </label>
            <FieldError id="acknowledged-error" message={errors.acknowledged} />
          </div>
          <ErrorMessage error={submitError} title="Your report was not submitted" />
          <p aria-live="polite" className="text-sm">
            {progress}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" onClick={back} disabled={submitting}>
              Back
            </button>
            <button className="btn-primary" disabled={submitting}>
              {submitting ? "Submitting…" : "Submit report"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

function StepButtons({ onBack, nextLabel = "Continue" }: { onBack: () => void; nextLabel?: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      <button type="button" className="btn-secondary" onClick={onBack}>
        Back
      </button>
      <button className="btn-primary">{nextLabel}</button>
    </div>
  );
}

function SummaryRow({ label, value, onEdit }: { label: string; value: string; onEdit: () => void }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-2">
      <div>
        <dt className="text-sm font-semibold">{label}</dt>
        <dd className="whitespace-pre-wrap break-words">{value}</dd>
      </div>
      <button type="button" className="text-sm underline" onClick={onEdit}>
        Edit<span className="sr-only"> {label.toLowerCase()}</span>
      </button>
    </div>
  );
}
