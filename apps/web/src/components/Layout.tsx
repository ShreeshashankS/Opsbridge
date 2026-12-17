/** Application shell: header, navigation and the signed-in user. */

import { NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../lib/auth";

function navClass({ isActive }: { isActive: boolean }): string {
  return [
    "rounded-md px-3 py-1.5 text-sm transition-colors",
    isActive ? "font-medium" : "",
  ].join(" ");
}

export function Layout(): JSX.Element {
  const { user, logout, can } = useAuth();

  return (
    <div className="min-h-full">
      <header
        className="sticky top-0 z-10 border-b"
        style={{ backgroundColor: "var(--surface-1)", borderColor: "var(--border)" }}
      >
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-4 py-3 sm:px-6">
          <NavLink to="/tickets" className="flex items-baseline gap-2">
            <span className="text-base font-semibold tracking-tight">OpsBridge</span>
            <span className="hidden text-xs sm:inline" style={{ color: "var(--text-secondary)" }}>
              support operations
            </span>
          </NavLink>

          <nav className="flex items-center gap-1" aria-label="Main">
            <NavLink to="/tickets" className={navClass}>
              Tickets
            </NavLink>
            {can("analytics") && (
              <NavLink to="/analytics" className={navClass}>
                Analytics
              </NavLink>
            )}
          </nav>

          <div className="ml-auto flex items-center gap-3">
            {user && (
              <div className="hidden text-right text-xs sm:block">
                <div className="font-medium">{user.name}</div>
                <div style={{ color: "var(--text-secondary)" }}>{user.role}</div>
              </div>
            )}
            <button type="button" className="btn btn-secondary" onClick={logout}>
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}
