import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { api, onTokenChange, refreshAccessToken, setAccessToken, setSessionUser } from "../api/client";
import type { LoginResponse, StaffUser } from "../api/types";
import { Loading } from "../components/Loading";

interface AuthValue {
  user: StaffUser | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<StaffUser>;
  logout: () => Promise<void>;
  can: (...permissions: string[]) => boolean;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<StaffUser | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let active = true;
    refreshAccessToken()
      .then(async (token) => {
        if (token && active) {
          const me = await api<StaffUser>("/api/v1/auth/me");
          setSessionUser(me.id);
          setUser(me);
        }
      })
      .catch(() => undefined)
      .finally(() => active && setReady(true));
    const off = onTokenChange((token) => {
      if (!token) setUser(null);
    });
    return () => {
      active = false;
      off();
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const data = await api<LoginResponse>("/api/v1/auth/login", { body: { email, password }, auth: false });
    setSessionUser(data.user.id);
    setAccessToken(data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      await api("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setSessionUser(null);
      setAccessToken(null);
      setUser(null);
    }
  }, []);

  const value = useMemo<AuthValue>(
    () => ({
      user,
      ready,
      login,
      logout,
      can: (...permissions) => Boolean(user && permissions.every((p) => user.permissions.includes(p))),
    }),
    [user, ready, login, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

export function RequireAuth({ children, permission }: { children: ReactNode; permission?: string }) {
  const { user, ready, can } = useAuth();
  const location = useLocation();
  if (!ready) return <Loading label="Checking sign-in…" />;
  if (!user) return <Navigate to="/staff/login" replace state={{ from: location.pathname }} />;
  if (permission && !can(permission)) {
    return (
      <div role="alert" className="card">
        <h1 className="text-xl font-bold">Not available for your role</h1>
        <p>Your account does not have permission to view this page.</p>
      </div>
    );
  }
  return <>{children}</>;
}

export function homeFor(user: StaffUser): string {
  if (user.permissions.includes("reports:read")) return "/staff";
  if (user.permissions.includes("analytics:read")) return "/staff/analytics";
  if (user.permissions.includes("admin:manage")) return "/staff/admin";
  return "/staff/audit";
}
