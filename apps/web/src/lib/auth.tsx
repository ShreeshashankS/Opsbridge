/** Session state: who is signed in, and how to sign in or out. */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api } from "./api";
import { ApiError, tokens } from "./http";
import type { User } from "./types";

type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  user: User | null;
  status: AuthStatus;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  can: (permission: ClientPermission) => boolean;
}

export type ClientPermission =
  | "assign"
  | "analytics"
  | "users"
  | "override";

const ROLE_PERMISSIONS: Record<User["role"], Set<ClientPermission>> = {
  agent: new Set<ClientPermission>(["override"]),
  supervisor: new Set<ClientPermission>(["override", "assign", "analytics", "users"]),
  admin: new Set<ClientPermission>(["override", "assign", "analytics", "users"]),
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }): JSX.Element {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [error, setError] = useState<string | null>(null);

  // Restore the session on load. A stored token is not proof of a valid one, so
  // this always asks the server who it belongs to.
  useEffect(() => {
    let cancelled = false;

    async function restore(): Promise<void> {
      if (!tokens.access) {
        setStatus("anonymous");
        return;
      }

      try {
        const current = await api.me();
        if (!cancelled) {
          setUser(current);
          setStatus("authenticated");
        }
      } catch {
        tokens.clear();
        if (!cancelled) {
          setStatus("anonymous");
        }
      }
    }

    void restore();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setError(null);
    try {
      const response = await api.login(email, password);
      tokens.set(response.access_token, response.refresh_token);
      setUser(response.user);
      setStatus("authenticated");
    } catch (cause) {
      const message =
        cause instanceof ApiError ? cause.message : "Could not reach the API";
      setError(message);
      throw cause;
    }
  }, []);

  const logout = useCallback(() => {
    tokens.clear();
    setUser(null);
    setStatus("anonymous");
  }, []);

  const can = useCallback(
    (permission: ClientPermission) => {
      if (!user) {
        return false;
      }
      return ROLE_PERMISSIONS[user.role]?.has(permission) ?? false;
    },
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ user, status, error, login, logout, can }),
    [user, status, error, login, logout, can],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return context;
}
