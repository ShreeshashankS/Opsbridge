/** Ticket detail: the workspace where an agent reviews and acts. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { PriorityTag, SlaBadge, StatusChip } from "../../components/primitives";
import { ErrorNotice, Spinner } from "../../components/states";
import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import {
  PRIORITIES,
  formatBytes,
  formatDateTime,
  humaniseIntent,
  label,
} from "../../lib/format";
import type { Priority, TicketDetail, TicketStatus } from "../../lib/types";
import { EventTimeline } from "./EventTimeline";
import { PredictionPanel } from "./PredictionPanel";

/**
 * Mirrors the server's transition table. The API is still the authority — this
 * copy exists so the UI only offers moves that will succeed, and a 422 from the
 * server is surfaced rather than silently swallowed.
 */
const ALLOWED_TRANSITIONS: Record<TicketStatus, TicketStatus[]> = {
  new: ["triaged", "in_progress", "closed"],
  triaged: ["assigned", "in_progress", "closed"],
  assigned: ["in_progress", "waiting_customer", "resolved"],
  in_progress: ["waiting_customer", "resolved", "assigned"],
  waiting_customer: ["in_progress", "resolved", "closed"],
  resolved: ["closed", "in_progress"],
  closed: [],
};

export function TicketDetailPage(): JSX.Element {
  const { ticketId = "" } = useParams();
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const ticketQuery = useQuery({
    queryKey: ["ticket", ticketId],
    queryFn: ({ signal }) => api.getTicket(ticketId, signal),
    // A ticket is immutable between mutations, but the SLA clock is not: refresh
    // periodically so "3m left" does not go stale while the page is open.
    refetchInterval: 60_000,
  });

  const agentsQuery = useQuery({
    queryKey: ["users"],
    queryFn: () => api.listUsers(),
    enabled: can("assign"),
    staleTime: 5 * 60_000,
  });

  const [comment, setComment] = useState("");

  const invalidate = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["ticket", ticketId] });
    void queryClient.invalidateQueries({ queryKey: ["tickets"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics"] });
  };

  const statusMutation = useMutation({
    mutationFn: (status: TicketStatus) => api.updateTicket(ticketId, { status }),
    onSuccess: invalidate,
  });

  const priorityMutation = useMutation({
    mutationFn: (priority: Priority) => api.updateTicket(ticketId, { priority }),
    onSuccess: invalidate,
  });

  const assignMutation = useMutation({
    mutationFn: (agentId: string) => api.assignTicket(ticketId, agentId),
    onSuccess: invalidate,
  });

  const commentMutation = useMutation({
    mutationFn: (body: string) => api.addComment(ticketId, body),
    onSuccess: () => {
      setComment("");
      invalidate();
    },
  });

  if (ticketQuery.isLoading) {
    return <Spinner label="Loading ticket…" />;
  }

  if (ticketQuery.isError) {
    return (
      <ErrorNotice
        message={(ticketQuery.error as Error).message}
        onRetry={() => void ticketQuery.refetch()}
      />
    );
  }

  const ticket = ticketQuery.data;
  if (!ticket) {
    return <ErrorNotice message="Ticket not found" />;
  }

  const agents = new Map((agentsQuery.data ?? []).map((agent) => [agent.id, agent]));
  const transitions = ALLOWED_TRANSITIONS[ticket.status] ?? [];

  function handleComment(event: FormEvent): void {
    event.preventDefault();
    if (comment.trim()) {
      commentMutation.mutate(comment.trim());
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to="/tickets" className="text-xs" style={{ color: "var(--text-secondary)" }}>
            ← Back to tickets
          </Link>
          <h1 className="mt-1 text-lg font-semibold tracking-tight">{ticket.subject}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-3 text-xs" style={{ color: "var(--text-secondary)" }}>
            <span>{ticket.customer_id}</span>
            <span>·</span>
            <span>opened {formatDateTime(ticket.created_at)}</span>
            <span>·</span>
            <span>{ticket.source}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <StatusChip status={ticket.status} />
          <PriorityTag priority={ticket.priority} />
          <SlaBadge sla={ticket.sla.status} minutesRemaining={ticket.sla.minutes_remaining} />
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <div className="space-y-4">
          <section className="card p-4">
            <h2 className="text-sm font-semibold">Description</h2>
            <p className="mt-2 whitespace-pre-wrap text-sm">{ticket.description}</p>
          </section>

          <AttachmentsSection ticket={ticket} onChanged={invalidate} />

          <section className="card p-4">
            <h2 className="text-sm font-semibold">Activity</h2>
            <div className="mt-3">
              <EventTimeline events={ticket.events} agents={agents} />
            </div>

            <form className="mt-4 border-t pt-3" style={{ borderColor: "var(--border)" }} onSubmit={handleComment}>
              <label htmlFor="comment" className="mb-1 block text-xs font-medium">
                Add a comment
              </label>
              <textarea
                id="comment"
                rows={2}
                className="input w-full"
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                placeholder="What did you find, and what happens next?"
              />
              {commentMutation.isError && (
                <p className="mt-1 text-xs" role="alert" style={{ color: "var(--status-critical)" }}>
                  {(commentMutation.error as Error).message}
                </p>
              )}
              <div className="mt-2 flex justify-end">
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={!comment.trim() || commentMutation.isPending}
                >
                  {commentMutation.isPending ? "Saving…" : "Comment"}
                </button>
              </div>
            </form>
          </section>
        </div>

        <div className="space-y-4">
          <PredictionPanel
            ticket={ticket}
            canOverride={can("override") && ticket.status !== "closed"}
          />

          <section className="card space-y-3 p-4">
            <h2 className="text-sm font-semibold">Routing</h2>

            <div>
              <label htmlFor="priority-select" className="mb-1 block text-xs">
                Priority
              </label>
              <select
                id="priority-select"
                className="input w-full"
                value={ticket.priority}
                onChange={(event) => priorityMutation.mutate(event.target.value as Priority)}
                disabled={priorityMutation.isPending}
              >
                {PRIORITIES.map((value) => (
                  <option key={value} value={value}>
                    {label(value)}
                  </option>
                ))}
              </select>
              {ticket.ai_suggested_priority &&
                ticket.ai_suggested_priority !== ticket.priority && (
                  <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
                    Model suggested {label(ticket.ai_suggested_priority)}
                  </p>
                )}
            </div>

            <div>
              <label htmlFor="status-select" className="mb-1 block text-xs">
                Move to status
              </label>
              <select
                id="status-select"
                className="input w-full"
                value=""
                onChange={(event) => {
                  if (event.target.value) {
                    statusMutation.mutate(event.target.value as TicketStatus);
                  }
                }}
                disabled={transitions.length === 0 || statusMutation.isPending}
              >
                <option value="">
                  {transitions.length === 0 ? "No further transitions" : "Choose a status…"}
                </option>
                {transitions.map((value) => (
                  <option key={value} value={value}>
                    {label(value)}
                  </option>
                ))}
              </select>
            </div>

            {can("assign") && (
              <div>
                <label htmlFor="assign-select" className="mb-1 block text-xs">
                  Assigned agent
                </label>
                <select
                  id="assign-select"
                  className="input w-full"
                  value={ticket.assigned_agent_id ?? ""}
                  onChange={(event) => {
                    if (event.target.value) {
                      assignMutation.mutate(event.target.value);
                    }
                  }}
                  disabled={assignMutation.isPending}
                >
                  <option value="">
                    {ticket.assigned_agent_id ? "Assigned" : "Unassigned — choose an agent"}
                  </option>
                  {(agentsQuery.data ?? []).map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {(statusMutation.isError || priorityMutation.isError || assignMutation.isError) && (
              <p className="text-xs" role="alert" style={{ color: "var(--status-critical)" }}>
                {(
                  (statusMutation.error ??
                    priorityMutation.error ??
                    assignMutation.error) as Error
                ).message}
              </p>
            )}
          </section>

          <section className="card space-y-2 p-4 text-xs">
            <h2 className="text-sm font-semibold">Details</h2>
            <Row term="Current intent" value={humaniseIntent(ticket.current_intent)} />
            <Row
              term="Model intent"
              value={humaniseIntent(ticket.prediction?.predicted_intent ?? null)}
            />
            <Row term="SLA deadline" value={formatDateTime(ticket.sla_deadline)} />
            <Row
              term="First response"
              value={ticket.first_response_at ? formatDateTime(ticket.first_response_at) : "—"}
            />
            <Row
              term="Resolved"
              value={ticket.resolved_at ? formatDateTime(ticket.resolved_at) : "—"}
            />
            {ticket.external_ref && <Row term="External ref" value={ticket.external_ref} />}
          </section>
        </div>
      </div>
    </div>
  );
}

function Row({ term, value }: { term: string; value: string }): JSX.Element {
  return (
    <div className="flex justify-between gap-3">
      <span style={{ color: "var(--text-secondary)" }}>{term}</span>
      <span className="text-right capitalize">{value}</span>
    </div>
  );
}

/**
 * Attachments.
 *
 * Downloads go through an authenticated fetch rather than a plain link: the
 * storage is private, so a bare `<a href>` would be rejected (and putting the
 * token in the URL would leak it into history and logs).
 */
function AttachmentsSection({
  ticket,
  onChanged,
}: {
  ticket: TicketDetail;
  onChanged: () => void;
}): JSX.Element {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const uploadMutation = useMutation({
    mutationFn: (file: File) => api.uploadAttachment(ticket.id, file),
    onSuccess: () => {
      setError(null);
      onChanged();
    },
    onError: (cause) => setError((cause as Error).message),
  });

  async function handleDownload(attachmentId: string, filename: string): Promise<void> {
    setBusyId(attachmentId);
    setError(null);
    try {
      const blob = await api.downloadAttachment(ticket.id, attachmentId);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="card p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">Attachments</h2>
        <label className="btn btn-secondary cursor-pointer">
          {uploadMutation.isPending ? "Uploading…" : "Attach file"}
          <input
            type="file"
            className="sr-only"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) {
                uploadMutation.mutate(file);
              }
              event.target.value = "";
            }}
          />
        </label>
      </div>

      {ticket.attachments.length === 0 ? (
        <p className="mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
          No files attached. Screenshots and statements help the next agent.
        </p>
      ) : (
        <ul className="mt-2 divide-y" style={{ borderColor: "var(--border)" }}>
          {ticket.attachments.map((attachment) => (
            <li key={attachment.id} className="flex items-center justify-between gap-3 py-2">
              <div className="min-w-0">
                <div className="truncate text-sm">{attachment.filename}</div>
                <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
                  {formatBytes(attachment.size_bytes)} · {formatDateTime(attachment.created_at)}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-secondary shrink-0"
                disabled={busyId === attachment.id}
                onClick={() => void handleDownload(attachment.id, attachment.filename)}
              >
                {busyId === attachment.id ? "Saving…" : "Download"}
              </button>
            </li>
          ))}
        </ul>
      )}

      {error && (
        <p className="mt-2 text-xs" role="alert" style={{ color: "var(--status-critical)" }}>
          {error}
        </p>
      )}
    </section>
  );
}
