import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type { AdminUser, Template, TenantSettings } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { useAsync } from "../components/useAsync";
import { ROLE_LABELS } from "../lib/copy";
import { formatDateTime } from "../lib/format";
import { useAuth } from "./auth";

const ROLES = Object.keys(ROLE_LABELS);

interface AdminCategory {
  id: string;
  key: string;
  label: string;
  examples: string;
  active: boolean;
  sort_order: number;
}

interface AdminTeam {
  id: string;
  name: string;
  description: string;
  active: boolean;
}

export function AdminPage() {
  const { user } = useAuth();
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const data = useAsync(
    () =>
      Promise.all([
        api<AdminUser[]>("/api/v1/admin/users"),
        api<AdminCategory[]>("/api/v1/admin/categories"),
        api<AdminTeam[]>("/api/v1/admin/teams"),
        api<Template[]>("/api/v1/admin/notification-templates"),
        api<TenantSettings>("/api/v1/admin/tenant"),
      ]),
    [],
  );

  async function run(work: () => Promise<unknown>, message: string) {
    setError(null);
    setNotice("");
    try {
      await work();
      setNotice(message);
      data.reload();
    } catch (err) {
      setError(err);
    }
  }

  if (data.loading && !data.data) return <Loading />;
  if (!data.data) return <ErrorMessage error={data.error} />;
  const [users, categories, teams, templates, tenant] = data.data;

  return (
    <section aria-labelledby="admin-h" className="space-y-4">
      <h1 id="admin-h" className="text-2xl font-bold">
        Administration
      </h1>
      <div aria-live="polite" className="text-sm font-semibold text-emerald-900">
        {notice}
      </div>
      <ErrorMessage error={error} title="The change was not saved" />

      <div className="card overflow-x-auto">
        <h2 className="mb-2 text-lg font-semibold">Staff accounts and roles</h2>
        <table className="table">
          <caption className="sr-only">Staff accounts</caption>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Email</th>
              <th scope="col">Status</th>
              <th scope="col">Roles and scopes</th>
              <th scope="col">Created</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <UserRow key={u.id} account={u} self={u.id === user?.id} onRun={run} />
            ))}
          </tbody>
        </table>
      </div>

      <CreateUser onRun={run} />

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card space-y-2">
          <h2 className="text-lg font-semibold">Categories</h2>
          <ul className="text-sm">
            {categories.map((c) => (
              <li key={c.id}>
                {c.label} <span className="font-mono text-xs">({c.key})</span> {c.active ? "" : "· inactive"}
              </li>
            ))}
          </ul>
          <SimpleForm
            title="Add category"
            fields={[
              ["key", "Key (lowercase_with_underscores)"],
              ["label", "Label"],
              ["examples", "Examples"],
            ]}
            onSubmit={(v) => run(() => api("/api/v1/admin/categories", { body: { key: v.key, label: v.label, examples: v.examples ?? "" } }), "Category saved.")}
          />
        </div>
        <div className="card space-y-2">
          <h2 className="text-lg font-semibold">Teams</h2>
          <ul className="text-sm">
            {teams.map((t) => (
              <li key={t.id}>
                {t.name} {t.active ? "" : "· inactive"}
              </li>
            ))}
          </ul>
          <SimpleForm
            title="Add team"
            fields={[
              ["name", "Team name"],
              ["description", "Description"],
            ]}
            onSubmit={(v) => run(() => api("/api/v1/admin/teams", { body: { name: v.name, description: v.description ?? "" } }), "Team created.")}
          />
        </div>
        <div className="card space-y-2">
          <h2 className="text-lg font-semibold">Notification templates</h2>
          <p className="text-sm">
            Templates may use only {"{municipality_name}"}, {"{category_label}"}, {"{general_area}"} and {"{reference}"}. References
            to plates, vehicles, owners, names or addresses are rejected by the server.
          </p>
          <ul className="space-y-1 text-sm">
            {templates.map((t) => (
              <li key={t.id}>
                <span className="font-semibold">{t.name}</span> {t.approved ? "(approved)" : "(not approved)"}
                <span className="block text-xs">{t.body}</span>
              </li>
            ))}
          </ul>
          <SimpleForm
            title="Add template"
            fields={[
              ["name", "Template name"],
              ["body", "Message body"],
            ]}
            onSubmit={(v) => run(() => api("/api/v1/admin/notification-templates", { body: { name: v.name, body: v.body, approved: true } }), "Template saved.")}
          />
        </div>
        <TenantForm tenant={tenant} onRun={run} />
      </div>
    </section>
  );
}

type Runner = (work: () => Promise<unknown>, message: string) => Promise<void>;

function UserRow({ account, self, onRun }: { account: AdminUser; self: boolean; onRun: Runner }) {
  const [roles, setRoles] = useState<string[]>(account.roles);
  return (
    <tr>
      <td>{account.display_name}</td>
      <td className="font-mono text-xs">{account.email}</td>
      <td>
        {account.status}
        {!self && (
          <button
            type="button"
            className="ml-2 text-xs underline"
            onClick={() =>
              void onRun(
                () => api(`/api/v1/admin/users/${account.id}`, { method: "PATCH", body: { status: account.status === "active" ? "disabled" : "active" } }),
                "Account status updated.",
              )
            }
          >
            {account.status === "active" ? "Disable" : "Enable"}
            <span className="sr-only"> {account.email}</span>
          </button>
        )}
      </td>
      <td>
        <fieldset disabled={self}>
          <legend className="sr-only">Roles for {account.email}</legend>
          <div className="flex flex-wrap gap-x-3">
            {ROLES.map((role) => (
              <label key={role} className="flex items-center gap-1 text-xs">
                <input
                  type="checkbox"
                  checked={roles.includes(role)}
                  onChange={(e) => setRoles(e.target.checked ? [...roles, role] : roles.filter((r) => r !== role))}
                />
                {ROLE_LABELS[role]}
              </label>
            ))}
          </div>
          {!self && (
            <button
              type="button"
              className="mt-1 text-xs underline"
              onClick={() => void onRun(() => api(`/api/v1/admin/users/${account.id}/roles`, { method: "PUT", body: { roles } }), "Roles updated.")}
            >
              Save roles<span className="sr-only"> for {account.email}</span>
            </button>
          )}
          {self && <p className="text-xs">You cannot change your own roles.</p>}
        </fieldset>
      </td>
      <td className="text-xs">{formatDateTime(account.created_at)}</td>
    </tr>
  );
}

function CreateUser({ onRun }: { onRun: Runner }) {
  const [form, setForm] = useState({ email: "", display_name: "", password: "", role: "intake_reviewer" });
  function submit(event: FormEvent) {
    event.preventDefault();
    void onRun(
      () => api("/api/v1/admin/users", { body: { email: form.email, display_name: form.display_name, password: form.password, roles: [form.role] } }),
      "Account created.",
    );
  }
  return (
    <form onSubmit={submit} className="card grid grid-cols-1 gap-3 sm:grid-cols-5" aria-labelledby="create-user-h">
      <h2 id="create-user-h" className="text-lg font-semibold sm:col-span-5">
        Create staff account
      </h2>
      <div>
        <label htmlFor="nu-email" className="label">
          Email
        </label>
        <input id="nu-email" type="email" className="input" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
      </div>
      <div>
        <label htmlFor="nu-name" className="label">
          Display name
        </label>
        <input id="nu-name" className="input" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} required />
      </div>
      <div>
        <label htmlFor="nu-pass" className="label">
          Temporary password (12+ characters)
        </label>
        <input id="nu-pass" type="password" autoComplete="new-password" className="input" minLength={12} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
      </div>
      <div>
        <label htmlFor="nu-role" className="label">
          Role
        </label>
        <select id="nu-role" className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {ROLES.map((r) => (
            <option key={r} value={r}>
              {ROLE_LABELS[r]}
            </option>
          ))}
        </select>
      </div>
      <div className="flex items-end">
        <button className="btn-primary w-full">Create</button>
      </div>
    </form>
  );
}

function SimpleForm({ title, fields, onSubmit }: { title: string; fields: [string, string][]; onSubmit: (values: Record<string, string>) => Promise<void> }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const id = title.toLowerCase().replace(/\s+/g, "-");
  return (
    <form
      className="space-y-2 border-t border-slate-200 pt-2"
      aria-label={title}
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit(values).then(() => setValues({}));
      }}
    >
      {fields.map(([name, label]) => (
        <div key={name}>
          <label htmlFor={`${id}-${name}`} className="label">
            {label}
          </label>
          <input id={`${id}-${name}`} className="input" value={values[name] ?? ""} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
        </div>
      ))}
      <button className="btn-secondary">{title}</button>
    </form>
  );
}

function TenantForm({ tenant, onRun }: { tenant: TenantSettings; onRun: Runner }) {
  const cfg = tenant.config;
  const [form, setForm] = useState({
    min_cell_size: String(cfg.min_cell_size ?? 5),
    retention_days: String(cfg.retention_days ?? 30),
    map_grid_degrees: String(cfg.map_grid_degrees ?? 0.01),
    ai_priority_threshold: String(cfg.ai_priority_threshold ?? 0.7),
    notifications_enabled: Boolean(cfg.notifications_enabled),
  });
  return (
    <form
      className="card space-y-2"
      aria-labelledby="tenant-h"
      onSubmit={(e) => {
        e.preventDefault();
        void onRun(
          () =>
            api("/api/v1/admin/tenant", {
              method: "PATCH",
              body: {
                min_cell_size: Number(form.min_cell_size),
                retention_days: Number(form.retention_days),
                map_grid_degrees: Number(form.map_grid_degrees),
                ai_priority_threshold: Number(form.ai_priority_threshold),
                notifications_enabled: form.notifications_enabled,
              },
            }),
          "Tenant settings saved.",
        );
      }}
    >
      <h2 id="tenant-h" className="text-lg font-semibold">
        Tenant settings – {tenant.name}
      </h2>
      {(
        [
          ["min_cell_size", "Small-cell suppression threshold (minimum 5)"],
          ["retention_days", "Evidence retention (days, prototype setting)"],
          ["map_grid_degrees", "Map generalization grid (degrees, minimum 0.005)"],
          ["ai_priority_threshold", "AI confidence for higher review priority (0–1)"],
        ] as const
      ).map(([name, label]) => (
        <div key={name}>
          <label htmlFor={`t-${name}`} className="label">
            {label}
          </label>
          <input id={`t-${name}`} inputMode="decimal" className="input" value={form[name]} onChange={(e) => setForm({ ...form, [name]: e.target.value })} />
        </div>
      ))}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={form.notifications_enabled} onChange={(e) => setForm({ ...form, notifications_enabled: e.target.checked })} />
        Notification sandbox enabled (simulated only; real delivery is never available)
      </label>
      <button className="btn-secondary">Save tenant settings</button>
    </form>
  );
}
