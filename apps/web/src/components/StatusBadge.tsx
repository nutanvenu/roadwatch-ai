import { NOTIFICATION_STATUS_LABELS, STATUS_LABELS } from "../lib/copy";
import { humanize } from "../lib/format";

const TONES: Record<string, string> = {
  awaiting_review: "bg-sky-100 text-sky-900 border-sky-300",
  in_review: "bg-indigo-100 text-indigo-900 border-indigo-300",
  needs_information: "bg-amber-100 text-amber-900 border-amber-300",
  accepted_for_routing: "bg-emerald-100 text-emerald-900 border-emerald-300",
  assigned: "bg-emerald-100 text-emerald-900 border-emerald-300",
  resolved: "bg-slate-200 text-slate-900 border-slate-400",
};

export function StatusBadge({ status, kind = "report" }: { status: string; kind?: "report" | "notification" }) {
  const labels = kind === "report" ? STATUS_LABELS : NOTIFICATION_STATUS_LABELS;
  const tone = TONES[status] ?? "bg-slate-100 text-slate-900 border-slate-300";
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-semibold ${tone}`}>
      {labels[status] ?? humanize(status)}
    </span>
  );
}
