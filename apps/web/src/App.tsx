import { createBrowserRouter, Navigate, RouterProvider } from "react-router-dom";
import { PublicLayout } from "./public/PublicLayout";
import { ReceiptPage } from "./public/ReceiptPage";
import { ReportWizard } from "./public/ReportWizard";
import { StatusLookupPage } from "./public/StatusLookupPage";
import { AdminPage } from "./staff/AdminPage";
import { AnalyticsPage } from "./staff/AnalyticsPage";
import { AuditLogPage } from "./staff/AuditLogPage";
import { AuthProvider, RequireAuth } from "./staff/auth";
import { CaseDetailPage } from "./staff/CaseDetailPage";
import { DashboardPage } from "./staff/DashboardPage";
import { LoginPage } from "./staff/LoginPage";
import { MapExplorerPage } from "./staff/MapExplorerPage";
import { NotificationsPage } from "./staff/NotificationsPage";
import { QueuePage } from "./staff/QueuePage";
import { StaffLayout } from "./staff/StaffLayout";

export const routes = [
  {
    path: "/",
    element: <PublicLayout />,
    children: [
      { index: true, element: <ReportWizard /> },
      { path: "receipt", element: <ReceiptPage /> },
      { path: "status", element: <StatusLookupPage /> },
    ],
  },
  { path: "/staff/login", element: <LoginPage /> },
  {
    path: "/staff",
    element: (
      <RequireAuth>
        <StaffLayout />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <RequireAuth permission="reports:read"><DashboardPage /></RequireAuth> },
      { path: "queue", element: <RequireAuth permission="reports:read"><QueuePage /></RequireAuth> },
      { path: "reports/:id", element: <RequireAuth permission="reports:read"><CaseDetailPage /></RequireAuth> },
      { path: "map", element: <RequireAuth permission="analytics:read"><MapExplorerPage /></RequireAuth> },
      { path: "analytics", element: <RequireAuth permission="analytics:read"><AnalyticsPage /></RequireAuth> },
      { path: "notifications", element: <RequireAuth permission="reports:read"><NotificationsPage /></RequireAuth> },
      { path: "admin", element: <RequireAuth permission="admin:manage"><AdminPage /></RequireAuth> },
      { path: "audit", element: <RequireAuth permission="audit:read"><AuditLogPage /></RequireAuth> },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
];

const router = createBrowserRouter(routes);

export function App() {
  return (
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  );
}
