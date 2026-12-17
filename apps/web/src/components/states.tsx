/** Loading, empty and error states. */

import type { ReactNode } from "react";

export function Spinner({ label }: { label?: string }): JSX.Element {
  return (
    <div className="flex items-center gap-3 py-8 text-sm" role="status">
      <span
        className="h-4 w-4 animate-spin rounded-full border-2 border-t-transparent"
        style={{ borderColor: "var(--baseline)", borderTopColor: "transparent" }}
        aria-hidden="true"
      />
      <span style={{ color: "var(--text-secondary)" }}>{label ?? "Loading…"}</span>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}): JSX.Element {
  return (
    <div
      className="card flex flex-col items-center gap-3 px-6 py-12 text-center"
      style={{ borderStyle: "dashed" }}
    >
      <div className="text-sm font-medium">{title}</div>
      {hint && (
        <p className="max-w-md text-sm" style={{ color: "var(--text-secondary)" }}>
          {hint}
        </p>
      )}
      {action}
    </div>
  );
}

export function ErrorNotice({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}): JSX.Element {
  return (
    <div
      className="flex items-start gap-3 rounded-lg border p-4 text-sm"
      role="alert"
      style={{ borderColor: "var(--border)", backgroundColor: "var(--surface-1)" }}
    >
      <span aria-hidden="true" style={{ color: "var(--status-critical)" }}>
        ■
      </span>
      <div className="flex-1">
        <div className="font-medium">Something went wrong</div>
        <div className="mt-0.5" style={{ color: "var(--text-secondary)" }}>
          {message}
        </div>
      </div>
      {onRetry && (
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
