import { describe, expect, it } from "vitest";
import { buildPayload, initialWizardState, validateFiles, validateStep, type WizardState } from "./wizard";

const filled: WizardState = {
  ...initialWizardState,
  immediateDanger: false,
  categoryKey: "parking_obstruction",
  description: "Vehicle blocking the curb ramp near the crossing.",
  locationMethod: "map_pin",
  latitude: 43.65,
  longitude: -79.38,
  acknowledged: true,
};

describe("wizard validation", () => {
  it("blocks the flow when someone is in immediate danger", () => {
    expect(validateStep(0, { ...initialWizardState, immediateDanger: true }).immediateDanger).toMatch(/911/);
    expect(validateStep(0, { ...initialWizardState, immediateDanger: null }).immediateDanger).toBeTruthy();
    expect(validateStep(0, { ...initialWizardState, immediateDanger: false })).toEqual({});
  });

  it("requires a category or help-me-choose and a meaningful description", () => {
    const errors = validateStep(1, { ...initialWizardState, description: "short" });
    expect(errors.category).toBeTruthy();
    expect(errors.description).toBeTruthy();
    expect(validateStep(1, { ...filled, categoryKey: "", helpMeClassify: true })).toEqual({});
  });

  it("rejects future incident times", () => {
    const future = new Date(Date.now() + 86_400_000).toISOString().slice(0, 16);
    expect(validateStep(1, { ...filled, incidentTime: future }).incidentTime).toBeTruthy();
  });

  it("allows location unknown but requires a pin for map method", () => {
    expect(validateStep(2, { ...filled, locationMethod: "unknown", latitude: null, longitude: null })).toEqual({});
    expect(validateStep(2, { ...filled, latitude: null }).location).toBeTruthy();
    expect(validateStep(2, { ...filled, locationMethod: "address_text", addressText: " " }).addressText).toBeTruthy();
  });

  it("requires consent and a valid value when sharing contact", () => {
    const errors = validateStep(4, { ...filled, reporterMode: "contact", contactValue: "bad" });
    expect(errors.contactValue).toBeTruthy();
    expect(errors.contactConsent).toBeTruthy();
    expect(validateStep(4, { ...filled, reporterMode: "contact", contactValue: "a@example.test", contactConsent: true })).toEqual({});
    expect(validateStep(4, filled)).toEqual({});
  });

  it("requires privacy acknowledgement before submit", () => {
    expect(validateStep(5, { ...filled, acknowledged: false }).acknowledged).toBeTruthy();
  });
});

describe("file validation", () => {
  const limits = { maxFiles: 2, maxBytes: 1000, types: ["image/jpeg", "image/png"] };
  it("rejects wrong types, oversized files and too many files", () => {
    expect(validateFiles([new File(["x"], "a.gif", { type: "image/gif" })], 0, limits)).toMatch(/JPEG or PNG/);
    expect(validateFiles([new File([new Uint8Array(2000)], "a.jpg", { type: "image/jpeg" })], 0, limits)).toMatch(/larger/);
    expect(validateFiles([new File(["x"], "a.jpg", { type: "image/jpeg" })], 2, limits)).toMatch(/up to 2/);
    expect(validateFiles([new File(["x"], "a.jpg", { type: "image/jpeg" })], 0, limits)).toBeNull();
  });
});

describe("payload", () => {
  it("is anonymous by default and never sends immediate_danger=true", () => {
    const payload = buildPayload(filled, "v1.0");
    expect(payload.reporter).toEqual({ mode: "anonymous" });
    expect(payload.immediate_danger).toBe(false);
    expect(payload.location).toEqual({ method: "map_pin", latitude: 43.65, longitude: -79.38 });
    expect(payload.privacy_notice_version).toBe("v1.0");
  });

  it("omits coordinates for unknown location and sends help-me-classify without category", () => {
    const payload = buildPayload({ ...filled, locationMethod: "unknown", helpMeClassify: true }, "v1.0");
    expect(payload.location).toEqual({ method: "unknown" });
    expect(payload.category_key).toBeNull();
    expect(payload.help_me_classify).toBe(true);
  });

  it("includes contact only with consent fields", () => {
    const payload = buildPayload({ ...filled, reporterMode: "contact", contactValue: " a@example.test ", contactConsent: true }, "v1.0");
    expect(payload.reporter).toEqual({ mode: "contact", contact_type: "email", contact_value: "a@example.test", contact_consent: true });
  });
});
