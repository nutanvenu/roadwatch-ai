import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { Receipt } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { RECEIVED_NOT_VERIFIED, STATUS_LABELS } from "../lib/copy";
import { formatDateTime } from "../lib/format";

export function StatusLookupPage() {
  const [reference, setReference] = useState("");
  const [token, setToken] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setReceipt(null);
    try {
      const ref = reference.trim().toUpperCase();
      setReceipt(
        await api<Receipt>(`/api/v1/public/reports/${encodeURIComponent(ref)}/receipt`, {
          headers: { "X-Receipt-Token": token.trim() },
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="lookup-heading" className="space-y-4">
      <h1 id="lookup-heading" className="text-2xl font-bold">
        Check a report
      </h1>
      <form onSubmit={onSubmit} className="card space-y-3" noValidate>
        <div>
          <label htmlFor="ref" className="label">
            Reference ID
          </label>
          <input id="ref" className="input font-mono" value={reference} onChange={(e) => setReference(e.target.value)} required autoComplete="off" />
        </div>
        <div>
          <label htmlFor="token" className="label">
            Receipt code
          </label>
          <input id="token" className="input font-mono" value={token} onChange={(e) => setToken(e.target.value)} required autoComplete="off" />
        </div>
        <button className="btn-primary" disabled={busy || !reference || !token}>
          {busy ? "Checking…" : "Check status"}
        </button>
      </form>
      <ErrorMessage error={error} title="We couldn’t find that report" />
      {receipt && (
        <div className="card space-y-1" aria-live="polite">
          <p>
            <strong>{receipt.reference}</strong>: {STATUS_LABELS[receipt.status] ?? receipt.status}
          </p>
          <p className="text-sm">Received {formatDateTime(receipt.received_at)}</p>
          <p className="text-sm">{RECEIVED_NOT_VERIFIED}</p>
        </div>
      )}
    </section>
  );
}
