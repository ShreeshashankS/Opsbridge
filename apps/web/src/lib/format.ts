/** Display formatting. Pure functions, no React. */

import type { Priority, SlaStatus, TicketStatus } from "./types";

const LABELS: Record<string, string> = {
  new: "New",
  triaged: "Triaged",
  assigned: "Assigned",
  in_progress: "In progress",
  waiting_customer: "Waiting on customer",
  resolved: "Resolved",
  closed: "Closed",
  low: "Low",
  medium: "Medium",
  high: "High",
  urgent: "Urgent",
  on_track: "On track",
  at_risk: "At risk",
  breached: "Breached",
  met: "Met",
};

export function label(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return LABELS[value] ?? value.replace(/_/g, " ");
}

export function humaniseIntent(intent: string | null | undefined): string {
  if (!intent) {
    return "Not classified";
  }
  return intent.replace(/_/g, " ");
}

export function percent(value: number, digits = 0): string {
  return `${(value * 100).toFixed(digits)}%`;
}

export function compactNumber(value: number): string {
  if (Math.abs(value) >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M`;
  }
  if (Math.abs(value) >= 10_000) {
    return `${(value / 1_000).toFixed(1)}K`;
  }
  return new Intl.NumberFormat().format(value);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(0)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function durationFromMinutes(minutes: number | null): string {
  if (minutes === null || Number.isNaN(minutes)) {
    return "—";
  }
  const rounded = Math.round(minutes);
  if (rounded < 60) {
    return `${rounded}m`;
  }
  const hours = Math.floor(rounded / 60);
  if (hours < 24) {
    const remainder = rounded % 60;
    return remainder ? `${hours}h ${remainder}m` : `${hours}h`;
  }
  const days = Math.floor(hours / 24);
  const leftover = hours % 24;
  return leftover ? `${days}d ${leftover}h` : `${days}d`;
}

/** Time until (or since) a deadline, phrased for a support agent under pressure. */
export function deadlineLabel(minutesRemaining: number, sla: SlaStatus): string {
  if (sla === "met") {
    return "Met";
  }
  if (minutesRemaining < 0) {
    return `${durationFromMinutes(Math.abs(minutesRemaining))} overdue`;
  }
  return `${durationFromMinutes(minutesRemaining)} left`;
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Format an ISO date (YYYY-MM-DD) for an axis label.
 *
 * Parsed as a local date rather than through `new Date(iso)`: the latter treats
 * a bare date as UTC midnight, which renders as the previous day for anyone west
 * of Greenwich — an off-by-one that is invisible in UTC and wrong in New York.
 */
export function formatDay(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);

  if (year && month && day) {
    return new Date(year, month - 1, day).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    });
  }

  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function relativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  const deltaSeconds = Math.round((then - Date.now()) / 1000);
  const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

  const thresholds: Array<[Intl.RelativeTimeFormatUnit, number]> = [
    ["second", 60],
    ["minute", 60],
    ["hour", 24],
    ["day", 7],
    ["week", 4.35],
    ["month", 12],
  ];

  let value = deltaSeconds;
  for (const [unit, divisor] of thresholds) {
    if (Math.abs(value) < divisor) {
      return formatter.format(Math.round(value), unit);
    }
    value /= divisor;
  }
  return formatter.format(Math.round(value), "year");
}

/** Priority ordering, highest first — used for sorting client-side lists. */
export const PRIORITY_ORDER: Record<Priority, number> = {
  urgent: 3,
  high: 2,
  medium: 1,
  low: 0,
};

export const PRIORITIES: Priority[] = ["urgent", "high", "medium", "low"];
export const STATUSES: TicketStatus[] = [
  "new",
  "triaged",
  "assigned",
  "in_progress",
  "waiting_customer",
  "resolved",
  "closed",
];
