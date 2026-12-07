import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Receipt } from "../api/types";
import { RECEIVED_NOT_VERIFIED, STATUS_LABELS } from "../lib/copy";
import { formatDateTime } from "../lib/format";

export interface ReceiptState {
  receipt: Receipt;
  receiptToken: string;
  uploadWarnings?: string[];
}

export function ReceiptView({ receipt, receiptToken, uploadWarnings }: ReceiptState) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => heading.current?.focus(), []);
  return (
    <section aria-labelledby="receipt-heading" className="space-y-4">
      <h1 id="receipt-heading" ref={heading} tabIndex={-1} className="text-2xl font-bold">
        Report received – not verified
      </h1>
      <div className="card space-y-3" data-testid="receipt">
        <p>{RECEIVED_NOT_VERIFIED}</p>
        <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <dt className="text-sm font-semibold">Reference ID</dt>
            <dd className="font-mono text-xl" data-testid="reference">
              {receipt.reference}
            </dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">Status</dt>
            <dd>{STATUS_LABELS[receipt.status] ?? receipt.status}</dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">Received</dt>
            <dd>{formatDateTime(receipt.received_at)}</dd>
          </div>
          <div>
            <dt className="text-sm font-semibold">Photos attached</dt>
            <dd>{receipt.evidence_count}</dd>
          </div>
        </dl>
      </div>
      {uploadWarnings && uploadWarnings.length > 0 && (
        <div role="alert" className="rounded-md border-2 border-amber-600 bg-amber-50 p-3">
          <p className="font-semibold">Some photos could not be attached:</p>
          <ul className="ml-5 list-disc">
            {uploadWarnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="card space-y-2">
        <h2 className="font-semibold">Receipt code</h2>
        <p className="text-sm">
          Save this code with your reference ID. It is the only way to check this report’s status, and it is not shown
          again.
        </p>
        <p className="break-all rounded bg-slate-100 p-2 font-mono text-sm" data-testid="receipt-token">
          {receiptToken}
        </p>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => {
            void navigator.clipboard?.writeText(`${receipt.reference} ${receiptToken}`).then(() => setCopied(true));
          }}
        >
          Copy reference and code
        </button>
        <p aria-live="polite" className="text-sm">
          {copied ? "Copied." : ""}
        </p>
      </div>
      <div className="card">
        <h2 className="font-semibold">What happens next</h2>
        <ul className="ml-5 list-disc text-sm">
          {receipt.next_steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export function ReceiptPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as ReceiptState | null;
  useEffect(() => {
    if (!state) navigate("/status", { replace: true });
  }, [state, navigate]);
  if (!state) return null;
  return <ReceiptView {...state} />;
}
