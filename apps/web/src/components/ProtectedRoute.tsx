/** Route guard and role gate. */

import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth, type ClientPermission } from "../lib/auth";
import { Spinner } from "./states";

export function ProtectedRoute(): JSX.Element {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return (
      <div className="flex min-h-full items-center justify-center">
        <Spinner label="Restoring session…" />
      </div>
    );
  }

  if (status === "anonymous") {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}

export function RequirePermission({
  permission,
  children,
}: {
  permission: ClientPermission;
  children: JSX.Element;
}): JSX.Element {
  const { can } = useAuth();

  if (!can(permission)) {
    return (
      <div className="card p-6 text-sm">
        <p className="font-medium">You do not have access to this page.</p>
        <p className="mt-1" style={{ color: "var(--text-secondary)" }}>
          Analytics require a supervisor or admin role.
        </p>
      </div>
    );
  }

  return children;
}
