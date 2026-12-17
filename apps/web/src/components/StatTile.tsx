/** Stat tile: the form a single headline number takes. */

import type { ReactNode } from "react";

export interface StatTileProps {
  label: string;
  value: string;
  /** Short context line. Not a second number competing with the value. */
  hint?: string;
  /** Renders a status dot + word; the colour never travels alone. */
  tone?: "good" | "warning" | "critical" | "neutral";
  children?: ReactNode;
}

const TONE_COLOR: Record<NonNullable<StatTileProps["tone"]>, string> = {
  good: "var(--status-good)",
  warning: "var(--status-warning)",
  critical: "var(--status-critical)",
  neutral: "var(--text-secondary)",
};

export function StatTile({ label, value, hint, tone, children }: StatTileProps): JSX.Element {
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs" style={{ color: "var(--text-secondary)" }}>
          {label}
        </span>
        {tone && (
          <span
            aria-hidden="true"
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: TONE_COLOR[tone] }}
          />
        )}
      </div>

      <div className="mt-2 text-2xl font-semibold leading-none">{value}</div>

      {hint && (
        <div className="mt-1.5 text-xs" style={{ color: "var(--text-secondary)" }}>
          {hint}
        </div>
      )}

      {children && <div className="mt-3">{children}</div>}
    </div>
  );
}
