/** Ticket queue: filter, sort and page through tickets. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { PriorityTag, SlaBadge, StatusChip } from "../../components/primitives";
import { EmptyState, ErrorNotice, Spinner } from "../../components/states";
import { api } from "../../lib/api";
import { PRIORITIES, STATUSES, humaniseIntent, label, relativeTime } from "../../lib/format";
import type { Priority, TicketFilters, TicketStatus } from "../../lib/types";

const PAGE_SIZE = 25;

export function TicketListPage(): JSX.Element {
  const queryClient = useQueryClient();

  const [search, setSearch] = useState("");
  const [statuses, setStatuses] = useState<TicketStatus[]>([]);
  const [priorities, setPriorities] = useState<Priority[]>([]);
  const [slaStatus, setSlaStatus] = useState<TicketFilters["sla_status"]>(undefined);
  const [unassigned, setUnassigned] = useState(false);
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);

  const filters: TicketFilters = {
    search: search.trim() || undefined,
    status: statuses.length ? statuses : undefined,
    priority: priorities.length ? priorities : undefined,
    sla_status: slaStatus,
    unassigned: unassigned || undefined,
    limit: PAGE_SIZE,
    offset,
    sort: "-created_at",
  };

  const ticketsQuery = useQuery({
    queryKey: ["tickets", filters],
    queryFn: ({ signal }) => api.listTickets(filters, signal),
  });

  function resetToFirstPage(): void {
    setOffset(0);
  }

  function toggle<T>(current: T[], value: T, apply: (next: T[]) => void): void {
    apply(current.includes(value) ? current.filter((item) => item !== value) : [...current, value]);
    resetToFirstPage();
  }

  const data = ticketsQuery.data;
  const total = data?.total ?? 0;
  const showingFrom = total === 0 ? 0 : offset + 1;
  const showingTo = Math.min(offset + PAGE_SIZE, total);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Tickets</h1>
          <p className="text-sm" style={{ color: "var(--text-secondary)" }}>
            {total} ticket{total === 1 ? "" : "s"} matching the current filters
          </p>
        </div>

        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setCreating((open) => !open)}
        >
          {creating ? "Cancel" : "New ticket"}
        </button>
      </div>

      {creating && (
        <NewTicketForm
          onCreated={() => {
            setCreating(false);
            void queryClient.invalidateQueries({ queryKey: ["tickets"] });
          }}
        />
      )}

      <div className="card space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="search"
            className="input w-full max-w-xs"
            placeholder="Search subject or description"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              resetToFirstPage();
            }}
            aria-label="Search tickets"
          />

          <select
            className="input"
            value={slaStatus ?? ""}
            aria-label="SLA filter"
            onChange={(event) => {
              setSlaStatus((event.target.value || undefined) as TicketFilters["sla_status"]);
              resetToFirstPage();
            }}
          >
            <option value="">Any SLA state</option>
            <option value="breached">Breached</option>
            <option value="on_track">Deadline ahead</option>
            <option value="open">Open</option>
            <option value="met">Met</option>
          </select>

          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={unassigned}
              onChange={(event) => {
                setUnassigned(event.target.checked);
                resetToFirstPage();
              }}
            />
            Unassigned only
          </label>
        </div>

        <div className="flex flex-wrap gap-4">
          <FilterGroup
            legend="Status"
            values={STATUSES}
            selected={statuses}
            onToggle={(value) => toggle(statuses, value, setStatuses)}
          />
          <FilterGroup
            legend="Priority"
            values={PRIORITIES}
            selected={priorities}
            onToggle={(value) => toggle(priorities, value, setPriorities)}
          />
        </div>
      </div>

      {ticketsQuery.isLoading && <Spinner label="Loading tickets…" />}

      {ticketsQuery.isError && (
        <ErrorNotice
          message={(ticketsQuery.error as Error).message}
          onRetry={() => void ticketsQuery.refetch()}
        />
      )}

      {data && data.items.length === 0 && (
        <EmptyState
          title="No tickets match these filters"
          hint="Clear a filter, or send a burst from the mock CRM to populate the queue."
        />
      )}

      {data && data.items.length > 0 && (
        <div className="card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr
                  className="text-left text-xs"
                  style={{ color: "var(--text-secondary)", borderBottom: "1px solid var(--border)" }}
                >
                  <th className="px-4 py-2 font-medium">Ticket</th>
                  <th className="px-4 py-2 font-medium">Intent</th>
                  <th className="px-4 py-2 font-medium">Priority</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">SLA</th>
                  <th className="px-4 py-2 font-medium">Updated</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((ticket) => (
                  <tr
                    key={ticket.id}
                    style={{ borderBottom: "1px solid var(--border)" }}
                    className="align-top"
                  >
                    <td className="px-4 py-3">
                      <Link to={`/tickets/${ticket.id}`} className="font-medium hover:underline">
                        {ticket.subject}
                      </Link>
                      <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
                        {ticket.customer_id} · {ticket.source}
                        {ticket.assigned_agent_id ? "" : " · unassigned"}
                      </div>
                    </td>
                    <td className="px-4 py-3 capitalize" style={{ color: "var(--text-secondary)" }}>
                      {humaniseIntent(ticket.current_intent)}
                    </td>
                    <td className="px-4 py-3">
                      <PriorityTag priority={ticket.priority} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusChip status={ticket.status} />
                    </td>
                    <td className="px-4 py-3">
                      <SlaBadge
                        sla={ticket.sla.status}
                        minutesRemaining={ticket.sla.minutes_remaining}
                      />
                    </td>
                    <td
                      className="whitespace-nowrap px-4 py-3 text-xs"
                      style={{ color: "var(--text-secondary)" }}
                    >
                      {relativeTime(ticket.updated_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div
            className="flex items-center justify-between gap-3 px-4 py-3 text-xs"
            style={{ borderTop: "1px solid var(--border)", color: "var(--text-secondary)" }}
          >
            <span className="tabular">
              Showing {showingFrom}–{showingTo} of {total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                Previous
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Next
              </button>
            </div>
          </div>
        </div>
      )}

      <p className="text-xs" style={{ color: "var(--text-secondary)" }}>
        {label("triaged")} tickets with a low-confidence prediction are waiting for a human
        decision — open one to confirm or correct the model.
      </p>
    </div>
  );
}

function FilterGroup<T extends string>({
  legend,
  values,
  selected,
  onToggle,
}: {
  legend: string;
  values: T[];
  selected: T[];
  onToggle: (value: T) => void;
}): JSX.Element {
  return (
    <fieldset className="flex flex-wrap items-center gap-2">
      <legend className="sr-only">{legend}</legend>
      <span className="mr-1 text-xs" style={{ color: "var(--text-secondary)" }}>
        {legend}
      </span>
      {values.map((value) => {
        const active = selected.includes(value);
        return (
          <button
            key={value}
            type="button"
            aria-pressed={active}
            onClick={() => onToggle(value)}
            className="rounded-full border px-2.5 py-1 text-xs capitalize"
            style={{
              borderColor: active ? "var(--series-1)" : "var(--border)",
              color: active ? "var(--series-1)" : "var(--text-secondary)",
              backgroundColor: active ? "var(--page)" : "transparent",
            }}
          >
            {label(value)}
          </button>
        );
      })}
    </fieldset>
  );
}

function NewTicketForm({ onCreated }: { onCreated: () => void }): JSX.Element {
  const [customerId, setCustomerId] = useState("");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<Priority | "">("");

  const mutation = useMutation({
    mutationFn: () =>
      api.createTicket({
        customer_id: customerId.trim(),
        subject: subject.trim(),
        description: description.trim(),
        ...(priority ? { priority } : {}),
      }),
    onSuccess: onCreated,
  });

  const predictMutation = useMutation({
    mutationFn: () => api.predict(description.trim()),
  });

  function handleSubmit(event: FormEvent): void {
    event.preventDefault();
    mutation.mutate();
  }

  const preview = predictMutation.data;

  return (
    <form className="card space-y-3 p-4" onSubmit={handleSubmit}>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="customer" className="mb-1 block text-xs font-medium">
            Customer reference
          </label>
          <input
            id="customer"
            required
            className="input w-full"
            value={customerId}
            onChange={(event) => setCustomerId(event.target.value)}
          />
        </div>
        <div>
          <label htmlFor="priority" className="mb-1 block text-xs font-medium">
            Priority (optional — the model recommends one otherwise)
          </label>
          <select
            id="priority"
            className="input w-full"
            value={priority}
            onChange={(event) => setPriority(event.target.value as Priority | "")}
          >
            <option value="">Let the model recommend</option>
            {PRIORITIES.map((value) => (
              <option key={value} value={value}>
                {label(value)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div>
        <label htmlFor="subject" className="mb-1 block text-xs font-medium">
          Subject
        </label>
        <input
          id="subject"
          required
          className="input w-full"
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
        />
      </div>

      <div>
        <label htmlFor="description" className="mb-1 block text-xs font-medium">
          Description
        </label>
        <textarea
          id="description"
          required
          rows={3}
          className="input w-full"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>

      {/* Classify before creating: the agent sees the model's opinion and can
          override the priority below before anything is persisted. */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!description.trim() || predictMutation.isPending}
          onClick={() => predictMutation.mutate()}
        >
          {predictMutation.isPending ? "Checking…" : "Check likely intent"}
        </button>

        {predictMutation.isError && (
          <span className="text-xs" style={{ color: "var(--status-critical)" }}>
            {(predictMutation.error as Error).message}
          </span>
        )}

        {preview && (
          <span className="text-xs">
            {preview.predicted_intent ? (
              <>
                Likely <strong className="capitalize">{humaniseIntent(preview.predicted_intent)}</strong>{" "}
                at {Math.round(preview.confidence * 100)}% confidence
              </>
            ) : (
              <>
                <span aria-hidden="true" style={{ color: "var(--status-warning)" }}>
                  ▲{" "}
                </span>
                Not confident enough to recommend. Best guess is{" "}
                <em className="capitalize">{humaniseIntent(preview.suggested_intent)}</em> at{" "}
                {Math.round(preview.confidence * 100)}% (threshold{" "}
                {Math.round(preview.threshold * 100)}%) — a reviewer will decide.
              </>
            )}
          </span>
        )}
      </div>

      {mutation.isError && (
        <p className="text-sm" role="alert" style={{ color: "var(--status-critical)" }}>
          {(mutation.error as Error).message}
        </p>
      )}

      <div className="flex justify-end">
        <button type="submit" className="btn btn-primary" disabled={mutation.isPending}>
          {mutation.isPending ? "Creating…" : "Create ticket"}
        </button>
      </div>
    </form>
  );
}
