import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { DemoBanner } from "../components/DemoBanner";
import { SkipLink } from "../components/SkipLink";
import { ROLE_LABELS } from "../lib/copy";
import { useAuth } from "./auth";

const NAV = [
  { to: "/staff", label: "Dashboard", perm: "reports:read", end: true },
  { to: "/staff/queue", label: "Review queue", perm: "reports:read" },
  { to: "/staff/map", label: "Map explorer", perm: "analytics:read" },
  { to: "/staff/analytics", label: "Analytics", perm: "analytics:read" },
  { to: "/staff/notifications", label: "Notification sandbox", perm: "notifications:draft" },
  { to: "/staff/admin", label: "Admin", perm: "admin:manage" },
  { to: "/staff/audit", label: "Audit log", perm: "audit:read" },
];

export function StaffLayout() {
  const { user, logout, can } = useAuth();
  const navigate = useNavigate();
  return (
    <div className="flex min-h-screen flex-col">
      <SkipLink />
      <DemoBanner />
      <header className="border-b border-slate-300 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-3">
          <p className="text-lg font-bold text-brand-800">
            RoadWatch AI <span className="text-sm font-normal text-slate-700">staff portal (prototype)</span>
          </p>
          {user && (
            <div className="flex items-center gap-3 text-sm">
              <span>
                <span className="font-semibold">{user.display_name}</span>
                <span className="block text-xs text-slate-700">
                  {user.roles.map((r) => ROLE_LABELS[r] ?? r).join(", ")} · {user.tenant.name}
                </span>
              </span>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  void logout().then(() => navigate("/staff/login"));
                }}
              >
                Sign out
              </button>
            </div>
          )}
        </div>
        <nav aria-label="Staff" className="mx-auto max-w-7xl px-4">
          <ul className="flex flex-wrap gap-1">
            {NAV.filter((item) => can(item.perm) || (item.perm === "notifications:draft" && can("notifications:approve"))).map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    `inline-block min-h-[44px] border-b-4 px-3 py-2 text-sm font-semibold ${
                      isActive ? "border-brand-700 text-brand-800" : "border-transparent text-slate-800 hover:border-slate-400"
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
        <Outlet />
      </main>
    </div>
  );
}
