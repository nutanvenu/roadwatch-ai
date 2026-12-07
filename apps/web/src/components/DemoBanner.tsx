import { DEMO_LABEL, PROTOTYPE_NOTICE } from "../lib/copy";

export function DemoBanner({ demo = true }: { demo?: boolean }) {
  return (
    <div role="note" aria-label="Demo mode notice" className="bg-amber-300 px-4 py-2 text-center text-sm text-slate-950">
      {demo && <strong className="mr-2 font-extrabold tracking-wide">{DEMO_LABEL}</strong>}
      <span>{PROTOTYPE_NOTICE}</span>
    </div>
  );
}
