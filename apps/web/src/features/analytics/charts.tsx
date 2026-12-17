/**
 * Chart building blocks.
 *
 * Every chart on the dashboard plots one series, so none of them needs a legend:
 * the card title says what is being counted, and the axis carries the categories.
 * Colours come from the CSS tokens in `index.css` (the validated reference
 * palette), so light and dark are handled by the stylesheet rather than by
 * branching in React.
 */

import type { ReactNode } from "react";

export const CHART = {
  series: "var(--series-1)",
  grid: "var(--grid)",
  baseline: "var(--baseline)",
  muted: "var(--text-secondary)",
  critical: "var(--status-critical)",
} as const;

export const AXIS_TICK = { fill: CHART.muted, fontSize: 11 } as const;

export interface TableSpec {
  columns: string[];
  rows: Array<Array<string | number>>;
}

interface TooltipEntry {
  name?: string | number;
  value?: string | number;
  payload?: Record<string, unknown>;
}

interface SeriesTooltipProps {
  active?: boolean;
  payload?: TooltipEntry[];
  label?: string | number;
  formatValue?: (value: number) => string;
  formatLabel?: (label: string | number) => string;
}

export function SeriesTooltip({
  active,
  payload,
  label,
  formatValue,
  formatLabel,
}: SeriesTooltipProps): JSX.Element | null {
  if (!active || !payload || payload.length === 0) {
    return null;
  }

  const entry = payload[0];
  const raw = typeof entry?.value === "number" ? entry.value : Number(entry?.value ?? 0);

  return (
    <div
      className="rounded-md border px-2.5 py-1.5 text-xs shadow-sm"
      style={{
        backgroundColor: "var(--surface-1)",
        borderColor: "var(--border)",
        color: "var(--text-primary)",
      }}
    >
      <div style={{ color: "var(--text-secondary)" }}>
        {label !== undefined && formatLabel ? formatLabel(label) : String(label ?? "")}
      </div>
      <div className="tabular font-medium">
        {formatValue ? formatValue(raw) : raw.toLocaleString()}
      </div>
    </div>
  );
}

/**
 * A titled chart with its data behind a disclosure.
 *
 * The table is not decoration: it is the accessible alternative to the chart,
 * and it carries every value the direct labels leave out.
 */
export function ChartCard({
  title,
  subtitle,
  table,
  children,
}: {
  title: string;
  subtitle?: string;
  table: TableSpec;
  children: ReactNode;
}): JSX.Element {
  return (
    <section className="card p-4">
      <div className="mb-3">
        <h2 className="text-sm font-semibold">{title}</h2>
        {subtitle && (
          <p className="mt-0.5 text-xs" style={{ color: "var(--text-secondary)" }}>
            {subtitle}
          </p>
        )}
      </div>

      {children}

      <details className="mt-3">
        <summary className="cursor-pointer text-xs" style={{ color: "var(--text-secondary)" }}>
          View as table
        </summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr style={{ color: "var(--text-secondary)" }}>
                {table.columns.map((column) => (
                  <th key={column} className="py-1 text-left font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row, index) => (
                <tr key={index} style={{ borderTop: "1px solid var(--border)" }}>
                  {row.map((cell, cellIndex) => (
                    <td
                      key={cellIndex}
                      className={cellIndex === 0 ? "py-1" : "py-1 tabular"}
                    >
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
