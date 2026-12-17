/**
 * The AI recommendation panel — where the "model recommends, human decides"
 * rule becomes a visible piece of UI.
 *
 * The original prediction is shown as a fact that never changes. When a
 * reviewer corrects it, both values stay on screen and the correction is
 * recorded as a separate event, so nobody can mistake a corrected ticket for a
 * confidently classified one.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api } from "../../lib/api";
import { PRIORITIES, humaniseIntent, label } from "../../lib/format";
import type { Priority, TicketDetail } from "../../lib/types";
import { ConfidenceBar } from "../../components/primitives";

export function PredictionPanel({
  ticket,
  canOverride,
}: {
  ticket: TicketDetail;
  canOverride: boolean;
}): JSX.Element {
  const queryClient = useQueryClient();
  const prediction = ticket.prediction;

  const [correctedIntent, setCorrectedIntent] = useState(ticket.current_intent ?? "");
  const [correctedPriority, setCorrectedPriority] = useState<Priority | "">("");
  const [reason, setReason] = useState("");

  const mutation = useMutation({
    mutationFn: () =>
      api.submitFeedback(ticket.id, {
        ...(correctedIntent.trim() && correctedIntent.trim() !== prediction?.predicted_intent
          ? { corrected_intent: correctedIntent.trim() }
          : {}),
        ...(correctedPriority ? { corrected_priority: correctedPriority } : {}),
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      }),
    onSuccess: () => {
      setReason("");
      setCorrectedPriority("");
      void queryClient.invalidateQueries({ queryKey: ["ticket", ticket.id] });
      void queryClient.invalidateQueries({ queryKey: ["tickets"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
  });

  function handleSubmit(event: FormEvent): void {
    event.preventDefault();
    mutation.mutate();
  }

  const intentChanged =
    correctedIntent.trim().length > 0 && correctedIntent.trim() !== prediction?.predicted_intent;
  const canSubmit = intentChanged || correctedPriority !== "";

  return (
    <section className="card p-4" aria-labelledby="prediction-heading">
      <div className="flex items-center justify-between gap-2">
        <h2 id="prediction-heading" className="text-sm font-semibold">
          AI recommendation
        </h2>
        {prediction && (
          <span className="text-xs" style={{ color: "var(--text-secondary)" }}>
            {prediction.model_version}
          </span>
        )}
      </div>

      {!prediction ? (
        <p className="mt-3 text-sm" style={{ color: "var(--text-secondary)" }}>
          No prediction yet. The worker classifies new tickets shortly after they arrive.
        </p>
      ) : (
        <>
          <div className="mt-3 space-y-1">
            <div className="text-xs" style={{ color: "var(--text-secondary)" }}>
              Predicted intent
            </div>
            <div className="text-base font-medium capitalize">
              {humaniseIntent(prediction.predicted_intent)}
            </div>
            <ConfidenceBar confidence={prediction.confidence} />
          </div>

          {prediction.runner_up_intent && (
            <p className="mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
              Runner-up: {humaniseIntent(prediction.runner_up_intent)} (
              {Math.round((prediction.runner_up_confidence ?? 0) * 100)}%)
            </p>
          )}

          {prediction.is_low_confidence && (
            <div
              className="mt-3 flex gap-2 rounded-md border p-2.5 text-xs"
              style={{ borderColor: "var(--border)" }}
            >
              <span aria-hidden="true" style={{ color: "var(--status-warning)" }}>
                ▲
              </span>
              <span>
                Low confidence. The recommendation was <strong>not</strong> applied
                automatically — this ticket is waiting for a human decision.
              </span>
            </div>
          )}

          {ticket.is_overridden && (
            <div
              className="mt-3 rounded-md border p-2.5 text-xs"
              style={{ borderColor: "var(--border)" }}
            >
              <div style={{ color: "var(--text-secondary)" }}>Reviewed — current intent</div>
              <div className="mt-0.5 capitalize">{humaniseIntent(ticket.current_intent)}</div>
              <div className="mt-1" style={{ color: "var(--text-secondary)" }}>
                The original prediction is preserved in the audit trail below.
              </div>
            </div>
          )}
        </>
      )}

      <div className="mt-4 border-t pt-3" style={{ borderColor: "var(--border)" }}>
        <div className="mb-2 flex items-baseline justify-between">
          <span className="text-xs font-medium">Review this recommendation</span>
          {!canOverride && (
            <span className="text-xs" style={{ color: "var(--text-secondary)" }}>
              Read-only for your role
            </span>
          )}
        </div>

        {canOverride && (
          <form className="space-y-2" onSubmit={handleSubmit}>
            <div>
              <label htmlFor="corrected-intent" className="mb-1 block text-xs">
                Correct intent
              </label>
              <input
                id="corrected-intent"
                className="input w-full"
                placeholder={prediction?.predicted_intent ?? "e.g. declined_card_payment"}
                value={correctedIntent}
                onChange={(event) => setCorrectedIntent(event.target.value)}
              />
            </div>

            <div>
              <label htmlFor="corrected-priority" className="mb-1 block text-xs">
                Correct priority
              </label>
              <select
                id="corrected-priority"
                className="input w-full"
                value={correctedPriority}
                onChange={(event) => setCorrectedPriority(event.target.value as Priority | "")}
              >
                <option value="">Leave as {label(ticket.priority)}</option>
                {PRIORITIES.map((value) => (
                  <option key={value} value={value}>
                    {label(value)}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="reason" className="mb-1 block text-xs">
                Reason (recorded in the audit trail)
              </label>
              <input
                id="reason"
                className="input w-full"
                maxLength={2000}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            </div>

            {mutation.isError && (
              <p className="text-xs" role="alert" style={{ color: "var(--status-critical)" }}>
                {(mutation.error as Error).message}
              </p>
            )}

            <button type="submit" className="btn btn-primary w-full" disabled={!canSubmit || mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Record review"}
            </button>
            <p className="text-xs" style={{ color: "var(--text-secondary)" }}>
              Corrections are stored next to the original prediction; they never overwrite it.
            </p>
          </form>
        )}
      </div>
    </section>
  );
}
