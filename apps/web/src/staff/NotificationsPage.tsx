import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { NotificationConfig, NotificationItem } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { StatusBadge } from "../components/StatusBadge";
import { useAsync } from "../components/useAsync";
import { formatDateTime } from "../lib/format";
import { useAuth } from "./auth";

export function NotificationsPage() {
  const { user, can } = useAuth();
  const [params] = useSearchParams();
  const focus = params.get("id");
  const data = useAsync(
    () => Promise.all([api<NotificationConfig>("/api/v1/staff/notifications/config"), api<NotificationItem[]>("/api/v1/staff/notifications")]),
    [],
  );
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [channel, setChannel] = useState("email");

  async function act(id: string, path: string, body: unknown, message: string) {
    setError(null);
    setNotice("");
    try {
      await api(`/api/v1/staff/notifications/${id}/${path}`, { method: "POST", body });
      setNotice(message);
      data.reload();
    } catch (err) {
      setError(err);
    }
  }

  if (data.loading && !data.data) return <Loading />;
  if (!data.data) return <ErrorMessage error={data.error} />;
  const [config, items] = data.data;
  const ordered = focus ? [...items].sort((a) => (a.id === focus ? -1 : 0)) : items;
  return (
    <section aria-labelledby="notif-h" className="space-y-4">
      <h1 id="notif-h" className="text-2xl font-bold">
        Notification sandbox
      </h1>
      <div role="note" className="rounded-md border-2 border-slate-700 bg-white p-3" data-testid="sandbox-statement">
        <p className="font-semibold">
          Status: {config.system_status} · Real notifications: {config.real_notifications ? "on" : "off (enforced by the server)"}
        </p>
        <p className="text-sm">{config.statement}</p>
      </div>
      <div aria-live="polite" className="text-sm font-semibold text-emerald-900">
        {notice}
      </div>
      <ErrorMessage error={error} title="That notification action was not completed" />
      {ordered.length === 0 && <p>No sandbox notifications yet. Create a draft from a reviewed report.</p>}
      <ul className="space-y-3">
        {ordered.map((n) => {
          const own = n.created_by === user?.id;
          return (
            <li key={n.id} className={`card space-y-2 ${n.id === focus ? "border-brand-700" : ""}`} data-testid="notification">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge kind="notification" status={n.status} />
                <Link to={`/staff/reports/${n.report_id}`} className="font-mono underline">
                  {n.report_reference}
                </Link>
                <span className="text-xs">Created {formatDateTime(n.created_at)} · template v{n.template_version}</span>
              </div>
              <p className="rounded bg-slate-100 p-2 text-sm">{n.preview}</p>
              <p className="text-xs">Recipient: {n.recipient}</p>
              {n.decision_reason && <p className="text-xs">Decision reason: {n.decision_reason}</p>}
              <div className="flex flex-wrap items-end gap-2">
                {n.status === "draft" && can("notifications:draft") && (
                  <button type="button" className="btn-primary" onClick={() => void act(n.id, "submit", undefined, "Submitted for supervisor approval.")}>
                    Submit for approval
                  </button>
                )}
                {n.status === "pending_supervisor_approval" && can("notifications:approve") && (
                  <>
                    <div>
                      <label htmlFor={`reason-${n.id}`} className="label">
                        Decision reason
                      </label>
                      <input
                        id={`reason-${n.id}`}
                        className="input"
                        value={reasons[n.id] ?? ""}
                        onChange={(e) => setReasons({ ...reasons, [n.id]: e.target.value })}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={own}
                      title={own ? "A different supervisor must approve" : undefined}
                      onClick={() => void act(n.id, "approve", { reason: reasons[n.id] || null }, "Approved for sandbox.")}
                    >
                      Approve (sandbox)
                    </button>
                    <button type="button" className="btn-danger" onClick={() => void act(n.id, "reject", { reason: reasons[n.id] || null }, "Rejected.")}>
                      Reject
                    </button>
                    {own && <p className="text-xs">You created this draft; another supervisor must approve it.</p>}
                  </>
                )}
                {n.status === "approved-sandbox" && can("notifications:approve") && (
                  <>
                    <div>
                      <label htmlFor={`channel-${n.id}`} className="label">
                        Simulated channel
                      </label>
                      <select id={`channel-${n.id}`} className="input" value={channel} onChange={(e) => setChannel(e.target.value)}>
                        <option value="email">Email</option>
                        <option value="sms">SMS</option>
                        <option value="letter">Letter</option>
                      </select>
                    </div>
                    <button type="button" className="btn-primary" onClick={() => void act(n.id, "send-simulated", { channel }, "Simulated send logged. Nothing was delivered.")}>
                      Simulate send (no delivery)
                    </button>
                    <button type="button" className="btn-danger" onClick={() => void act(n.id, "send", undefined, "")}>
                      Attempt real send
                    </button>
                  </>
                )}
                {["draft", "pending_supervisor_approval", "approved-sandbox"].includes(n.status) && (
                  <button type="button" className="btn-secondary" onClick={() => void act(n.id, "cancel", { reason: reasons[n.id] || null }, "Cancelled.")}>
                    Cancel
                  </button>
                )}
              </div>
              {n.simulated_log.length > 0 && (
                <div>
                  <h2 className="text-sm font-semibold">Simulated send log</h2>
                  <ul className="text-xs">
                    {n.simulated_log.map((log) => (
                      <li key={log.id}>
                        {formatDateTime(log.simulated_at)} – {log.outcome}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
