/** Supervisor dashboard: operational health at a glance. */

import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { StatTile } from "../../components/StatTile";
import { ErrorNotice, Spinner } from "../../components/states";
import { api } from "../../lib/api";
import {
  compactNumber,
  durationFromMinutes,
  formatDay,
  humaniseIntent,
  label,
  percent,
} from "../../lib/format";
import { AXIS_TICK, CHART, ChartCard, SeriesTooltip } from "./charts";

const SLA_TARGET_PERCENT = 90;

export function AnalyticsPage(): JSX.Element {
  const summaryQuery = useQuery({
    queryKey: ["analytics", "summary"],
    queryFn: ({ signal }) => api.summary(signal),
    refetchInterval: 60_000,
  });

  const slaQuery = useQuery({
    queryKey: ["analytics", "sla"],
    queryFn: ({ signal }) => api.sla(signal),
    refetchInterval: 60_000,
  });

  if (summaryQuery.isLoading || slaQuery.isLoading) {
    return <Spinner label="Loading analytics…" />;
  }

  const error = summaryQuery.error ?? slaQuery.error;
  if (error) {
    return (
      <ErrorNotice
        message={(error as Error).message}
        onRetry={() => {
          void summaryQuery.refetch();
          void slaQuery.refetch();
        }}
      />
    );
  }

  const summary = summaryQuery.data!;
  const sla = slaQuery.data!;

  const volume = summary.volume_by_day.map((day) => ({
    date: day.date,
    count: day.count,
  }));

  const priorityMix = summary.by_priority.map((entry) => ({
    priority: label(entry.priority),
    count: entry.count,
  }));

  const topIntents = summary.top_intents.slice(0, 8).map((entry) => ({
    intent: humaniseIntent(entry.intent),
    count: entry.count,
  }));

  const compliance = sla.by_priority.map((entry) => ({
    priority: label(entry.priority),
    rate: Math.round(entry.compliance_rate * 1000) / 10,
    breached: entry.breached,
  }));

  const total24h = summary.predictions_last_24h;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">Analytics</h1>
        <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
          Support operations for the last 14 days. Refreshes every minute.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <StatTile
          label="Open tickets"
          value={compactNumber(summary.open_tickets)}
          hint={`of ${compactNumber(summary.total_tickets)} total`}
        />
        <StatTile
          label="Awaiting human review"
          value={compactNumber(summary.unresolved_low_confidence)}
          hint="Low-confidence predictions not yet reviewed"
          tone="warning"
        />
        <StatTile
          label="SLA breached"
          value={compactNumber(sla.breached_tickets)}
          hint={`${compactNumber(sla.at_risk_tickets)} at risk`}
          tone="critical"
        />
        <StatTile
          label="SLA compliance"
          value={percent(sla.compliance_rate, 1)}
          hint="Closed tickets that met their deadline"
        />
        <StatTile
          label="Average resolution"
          value={durationFromMinutes(summary.average_resolution_minutes)}
          hint="From creation to resolved"
        />
        <StatTile
          label="AI override rate"
          value={percent(summary.override_rate, 1)}
          hint="Classified tickets a human corrected"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard
          title="Ticket volume"
          subtitle="Tickets created per day"
          table={{
            columns: ["Day", "Tickets"],
            rows: volume.map((row) => [formatDay(row.date), row.count]),
          }}
        >
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={volume} margin={{ top: 8, right: 16, bottom: 0, left: -16 }}>
              <CartesianGrid stroke={CHART.grid} vertical={false} />
              <XAxis
                dataKey="date"
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={{ stroke: CHART.baseline }}
                tickFormatter={(value: string) => formatDay(value)}
                minTickGap={24}
              />
              <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} width={44} />
              <Tooltip
                content={
                  <SeriesTooltip
                    formatValue={(value) => `${value} tickets`}
                    formatLabel={(value) => formatDay(String(value))}
                  />
                }
                cursor={{ stroke: CHART.baseline, strokeWidth: 1 }}
              />
              <Line
                type="monotone"
                dataKey="count"
                stroke={CHART.series}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--surface-1)" }}
              />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Priority mix"
          subtitle="Open and closed tickets by priority"
          table={{
            columns: ["Priority", "Tickets"],
            rows: priorityMix.map((row) => [row.priority, row.count]),
          }}
        >
          <ResponsiveContainer width="100%" height={220}>
            <BarChart
              data={priorityMix}
              layout="vertical"
              margin={{ top: 4, right: 32, bottom: 0, left: 8 }}
            >
              <CartesianGrid stroke={CHART.grid} horizontal={false} />
              <XAxis type="number" tick={AXIS_TICK} tickLine={false} axisLine={false} />
              <YAxis
                type="category"
                dataKey="priority"
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={{ stroke: CHART.baseline }}
                width={72}
              />
              <Tooltip
                content={<SeriesTooltip formatValue={(value) => `${value} tickets`} />}
                cursor={{ fill: "var(--page)" }}
              />
              <Bar
                dataKey="count"
                fill={CHART.series}
                radius={[0, 4, 4, 0]}
                maxBarSize={24}
              />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Top intents"
          subtitle="Most frequent customer intents, last 14 days"
          table={{
            columns: ["Intent", "Tickets"],
            rows: topIntents.map((row) => [row.intent, row.count]),
          }}
        >
          <ResponsiveContainer width="100%" height={260}>
            <BarChart
              data={topIntents}
              layout="vertical"
              margin={{ top: 4, right: 32, bottom: 0, left: 8 }}
            >
              <CartesianGrid stroke={CHART.grid} horizontal={false} />
              <XAxis type="number" tick={AXIS_TICK} tickLine={false} axisLine={false} />
              <YAxis
                type="category"
                dataKey="intent"
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={{ stroke: CHART.baseline }}
                width={148}
              />
              <Tooltip
                content={<SeriesTooltip formatValue={(value) => `${value} tickets`} />}
                cursor={{ fill: "var(--page)" }}
              />
              <Bar
                dataKey="count"
                fill={CHART.series}
                radius={[0, 4, 4, 0]}
                maxBarSize={16}
              />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="SLA compliance by priority"
          subtitle={`Share of closed tickets that met their deadline · target ${SLA_TARGET_PERCENT}%`}
          table={{
            columns: ["Priority", "Compliance", "Breached (open)"],
            rows: compliance.map((row) => [row.priority, `${row.rate}%`, row.breached]),
          }}
        >
          <ResponsiveContainer width="100%" height={220}>
            <BarChart
              data={compliance}
              margin={{ top: 8, right: 8, bottom: 0, left: -20 }}
            >
              <CartesianGrid stroke={CHART.grid} vertical={false} />
              <XAxis
                dataKey="priority"
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={{ stroke: CHART.baseline }}
              />
              <YAxis
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={false}
                domain={[0, 100]}
                tickFormatter={(value: number) => `${value}%`}
                width={44}
              />
              <Tooltip
                content={<SeriesTooltip formatValue={(value) => `${value}%`} />}
                cursor={{ fill: "var(--page)" }}
              />
              <ReferenceLine
                y={SLA_TARGET_PERCENT}
                stroke={CHART.muted}
                strokeDasharray="6 4"
                strokeWidth={1.5}
                label={{
                  value: `Target ${SLA_TARGET_PERCENT}%`,
                  position: "insideTopRight",
                  fill: CHART.muted,
                  fontSize: 11,
                }}
              />
              <Bar
                dataKey="rate"
                fill={CHART.series}
                radius={[4, 4, 0, 0]}
                maxBarSize={24}
              />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>

      <p className="text-xs" style={{ color: "var(--text-secondary)" }}>
        {compactNumber(total24h)} predictions in the last 24 hours. The override rate is
        the share of classified tickets a human corrected — the most useful signal of
        whether the model still fits the real ticket stream.
      </p>
    </div>
  );
}
