/** Append-only audit trail rendered as a vertical timeline. */

import { formatDateTime, humaniseIntent, label } from "../../lib/format";
import type { TicketEvent, User } from "../../lib/types";

function describe(event: TicketEvent): string {
  const payload = event.payload as Record<string, unknown>;

  switch (event.event_type) {
    case "created":
      return `Ticket created${payload["source"] ? ` from ${String(payload["source"])}` : ""}`;
    case "status_changed":
      return `Status changed from ${label(String(payload["from"]))} to ${label(String(payload["to"]))}`;
    case "assigned":
      return `Assigned to ${String(payload["agent_name"] ?? "an agent")}`;
    case "prediction_created":
      return `Model predicted “${humaniseIntent(String(payload["intent"]))}” (${Math.round(
        Number(payload["confidence"] ?? 0) * 100,
      )}% confidence)`;
    case "prediction_overridden": {
      const corrected = payload["corrected_intent"];
      const predicted = payload["predicted_intent"];
      if (corrected && predicted) {
        return `Reviewer corrected the intent from “${humaniseIntent(
          String(predicted),
        )}” to “${humaniseIntent(String(corrected))}”`;
      }
      if (corrected) {
        return `Reviewer set the intent to “${humaniseIntent(String(corrected))}”`;
      }
      return `Reviewer set the priority to ${label(String(payload["corrected_priority"]))}`;
    }
    case "comment_added":
      return String(payload["body"] ?? "Comment added");
    case "sla_breached":
      return `SLA breached — ${String(payload["minutes_overdue"] ?? "?")} minutes overdue`;
    case "sla_at_risk":
      return "SLA approaching its deadline";
    case "updated": {
      const changes = payload["changes"];
      if (changes && typeof changes === "object") {
        const fields = Object.keys(changes as Record<string, unknown>);
        return `Updated ${fields.join(", ")}`;
      }
      return "Ticket updated";
    }
    default:
      return label(event.event_type);
  }
}

export function EventTimeline({
  events,
  agents,
}: {
  events: TicketEvent[];
  agents: Map<string, User>;
}): JSX.Element {
  if (events.length === 0) {
    return (
      <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
        No events recorded yet.
      </p>
    );
  }

  return (
    <ol className="space-y-3">
      {events.map((event) => {
        const actor = event.actor_id ? agents.get(event.actor_id) : undefined;
        // Agents cannot read the user directory (it needs `users:read`), so a
        // human actor may be unresolvable. Say so rather than labelling a
        // person's action as "system".
        const actorLabel = actor
          ? actor.name
          : event.actor_id
            ? "another user"
            : "system";
        const isBreach = event.event_type === "sla_breached";

        return (
          <li key={event.id} className="flex gap-3">
            <span
              className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full"
              aria-hidden="true"
              style={{
                backgroundColor: isBreach ? "var(--status-critical)" : "var(--baseline)",
              }}
            />
            <div className="min-w-0">
              <div className="text-sm break-words">{describe(event)}</div>
              <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
                {formatDateTime(event.created_at)}
                {` · ${actorLabel}`}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
