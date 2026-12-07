import { Link, Outlet } from "react-router-dom";
import { DemoBanner } from "../components/DemoBanner";
import { SkipLink } from "../components/SkipLink";

export function PublicLayout() {
  return (
    <div className="flex min-h-screen flex-col">
      <SkipLink />
      <DemoBanner />
      <header className="border-b border-slate-300 bg-white">
        <div className="mx-auto flex max-w-2xl items-center justify-between px-4 py-3">
          <Link to="/" className="text-lg font-bold text-brand-800">
            RoadWatch AI <span className="text-sm font-normal text-slate-700">(prototype)</span>
          </Link>
          <nav aria-label="Public">
            <ul className="flex gap-4 text-sm">
              <li>
                <Link className="underline" to="/status">
                  Check a report
                </Link>
              </li>
              <li>
                <Link className="underline" to="/staff/login">
                  Staff sign-in
                </Link>
              </li>
            </ul>
          </nav>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-2xl flex-1 px-4 py-6">
        <Outlet />
      </main>
      <footer className="border-t border-slate-300 bg-white px-4 py-4 text-center text-xs text-slate-700">
        Prototype for evaluation with synthetic demo data. Not an official municipal service.
      </footer>
    </div>
  );
}
