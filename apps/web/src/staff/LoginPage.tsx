import { type FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { DemoBanner } from "../components/DemoBanner";
import { ErrorMessage } from "../components/ErrorMessage";
import { homeFor, useAuth } from "./auth";

const DEMO_ACCOUNTS = [
  ["reviewer@demo.roadwatch.test", "Intake reviewer"],
  ["supervisor@demo.roadwatch.test", "Municipal supervisor (+ sensitive evidence and contact scopes)"],
  ["supervisor2@demo.roadwatch.test", "Second supervisor (no sensitive scopes; for separation of duties)"],
  ["analyst@demo.roadwatch.test", "Analytics viewer"],
  ["admin@demo.roadwatch.test", "Platform administrator"],
  ["auditor@demo.roadwatch.test", "Auditor (read-only)"],
];

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const from = (location.state as { from?: string } | null)?.from;

  if (user) return <Navigate to={from ?? homeFor(user)} replace />;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const signedIn = await login(email.trim(), password);
      navigate(from ?? homeFor(signedIn), { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen">
      <DemoBanner />
      <main id="main" className="mx-auto max-w-md px-4 py-10">
        <h1 className="mb-4 text-2xl font-bold">Staff sign-in</h1>
        <form onSubmit={onSubmit} className="card space-y-3">
          <div>
            <label htmlFor="email" className="label">
              Email
            </label>
            <input id="email" type="email" autoComplete="username" className="input" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <div>
            <label htmlFor="password" className="label">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          <ErrorMessage error={error} title="Sign-in failed" />
          <button className="btn-primary w-full" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <section className="card mt-6 text-sm" aria-labelledby="demo-accounts">
          <h2 id="demo-accounts" className="font-semibold">
            Synthetic demo accounts
          </h2>
          <p className="mt-1">
            Password for all demo accounts: <code>RoadWatch-demo-2026!</code> (local demo only).
          </p>
          <ul className="mt-2 space-y-1">
            {DEMO_ACCOUNTS.map(([address, role]) => (
              <li key={address}>
                <button type="button" className="text-left underline" onClick={() => setEmail(address ?? "")}>
                  {address}
                </button>{" "}
                – {role}
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  );
}
