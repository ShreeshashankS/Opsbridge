/** Small presentational primitives shared across the app. */

import type { Priority, SlaStatus } from "../lib/types";
import { deadlineLabel, label } from "../lib/format";

const SEVERITY_BARS: Record<Priority, number> = {
  low: 1,
  medium: 2,
  high: 3,
  urgent: 4,
};

/**
 * Priority is an ordered severity rather than a state, so it is rendered as a
 * neutral chip with a bar glyph. The reserved status palette stays reserved for
 * actual states (SLA, health), where colour carries meaning together with a label.
 */
export function PriorityTag({ priority }: { priority: Priority }): JSX.Element {
  const filled = SEVERITY_BARS[priority];

  return (
    <span
      className="inline-flex items-center gap-2 rounded border px-2 py-0.5 text-xs font-medium"
      style={{ borderColor: "var(--border)" }}
      aria-label={`Priority: ${label(priority)}`}
    >
      <span className="flex items-end gap-[2px]" aria-hidden="true">
        {[1, 2, 3, 4].map((step) => (
          <span
            key={step}
            className="w-[3px] rounded-sm"
            style={{
              height: `${step * 3 + 2}px`,
              backgroundColor: step <= filled ? "var(--text-primary)" : "var(--grid)",
            }}
          />
        ))}
      </span>
      <span style={{ color: "var(--text-primary)" }}>{label(priority)}</span>
    </span>
  );
}

const SLA_TONE: Record<SlaStatus, { color: string; glyph: string }> = {
  // Each state ships a glyph as well as a colour, so the meaning survives
  // colour-blindness, greyscale printing and forced-colors mode.
  on_track: { color: "var(--status-good)", glyph: "●" },
  at_risk: { color: "var(--status-warning)", glyph: "▲" },
  breached: { color: "var(--status-critical)", glyph: "■" },
  met: { color: "var(--text-secondary)", glyph: "✓" },
};

export function SlaBadge({
  sla,
  minutesRemaining,
}: {
  sla: SlaStatus;
  minutesRemaining: number;
}): JSX.Element {
  const tone = SLA_TONE[sla];

  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      <span aria-hidden="true" style={{ color: tone.color }}>
        {tone.glyph}
      </span>
      <span style={{ color: "var(--text-primary)" }}>{label(sla)}</span>
      {sla !== "met" && (
        <span style={{ color: "var(--text-secondary)" }}>
          · {deadlineLabel(minutesRemaining, sla)}
        </span>
      )}
    </span>
  );
}

export function StatusChip({ status }: { status: string }): JSX.Element {
  return (
    <span
      className="inline-flex rounded px-2 py-0.5 text-xs"
      style={{
        backgroundColor: "var(--page)",
        border: "1px solid var(--border)",
        color: "var(--text-primary)",
      }}
    >
      {label(status)}
    </span>
  );
}

export function ConfidenceBar({ confidence }: { confidence: number }): JSX.Element {
  const width = Math.max(2, Math.round(confidence * 100));

  return (
    <div className="flex items-center gap-2" aria-hidden="true">
      <div
        className="h-1.5 w-24 overflow-hidden rounded-full"
        style={{ backgroundColor: "var(--grid)" }}
      >
        <div
          className="h-full rounded-full"
          style={{ width: `${width}%`, backgroundColor: "var(--series-1)" }}
        />
      </div>
      <span className="tabular text-xs" style={{ color: "var(--text-secondary)" }}>
        {width}%
      </span>
    </div>
  );
}
