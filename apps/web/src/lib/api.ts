/** Endpoint helpers. One place that knows the API's URL shapes. */

import { download, request, upload } from "./http";
import type {
  Attachment,
  Page,
  PredictResponse,
  Priority,
  SlaResponse,
  SummaryResponse,
  Ticket,
  TicketDetail,
  TicketEvent,
  TicketFilters,
  TicketStatus,
  TokenResponse,
  User,
} from "./types";

function queryString(params: Record<string, unknown>): string {
  const search = new URLSearchParams();

  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    if (Array.isArray(value)) {
      // The API reads repeatable query parameters, not comma-separated values.
      for (const item of value) {
        search.append(key, String(item));
      }
      continue;
    }
    search.set(key, String(value));
  }

  const rendered = search.toString();
  return rendered ? `?${rendered}` : "";
}

export const api = {
  login(email: string, password: string): Promise<TokenResponse> {
    return request<TokenResponse>("/api/v1/auth/login/json", {
      method: "POST",
      auth: false,
      body: { email, password },
    });
  },

  me(): Promise<User> {
    return request<User>("/api/v1/auth/me");
  },

  listTickets(filters: TicketFilters, signal?: AbortSignal): Promise<Page<Ticket>> {
    return request<Page<Ticket>>(`/api/v1/tickets${queryString({ ...filters })}`, { signal });
  },

  getTicket(id: string, signal?: AbortSignal): Promise<TicketDetail> {
    return request<TicketDetail>(`/api/v1/tickets/${id}`, { signal });
  },

  createTicket(payload: {
    customer_id: string;
    subject: string;
    description: string;
    priority?: Priority;
  }): Promise<Ticket> {
    return request<Ticket>("/api/v1/tickets", { method: "POST", body: payload });
  },

  updateTicket(
    id: string,
    patch: Partial<{
      subject: string;
      description: string;
      priority: Priority;
      status: TicketStatus;
      current_intent: string;
    }>,
  ): Promise<Ticket> {
    return request<Ticket>(`/api/v1/tickets/${id}`, { method: "PATCH", body: patch });
  },

  assignTicket(id: string, agentId: string): Promise<Ticket> {
    return request<Ticket>(`/api/v1/tickets/${id}/assign`, {
      method: "POST",
      body: { agent_id: agentId },
    });
  },

  submitFeedback(
    id: string,
    payload: { corrected_intent?: string; corrected_priority?: Priority; reason?: string },
  ): Promise<Ticket> {
    return request<Ticket>(`/api/v1/tickets/${id}/feedback`, {
      method: "POST",
      body: payload,
    });
  },

  addComment(id: string, body: string): Promise<TicketEvent> {
    return request<TicketEvent>(`/api/v1/tickets/${id}/comments`, {
      method: "POST",
      body: { body },
    });
  },

  /** Classify a message without creating a ticket. */
  predict(message: string): Promise<PredictResponse> {
    return request<PredictResponse>("/api/v1/predict", {
      method: "POST",
      body: { message },
    });
  },

  listAttachments(ticketId: string): Promise<Attachment[]> {
    return request<Attachment[]>(`/api/v1/tickets/${ticketId}/attachments`);
  },

  uploadAttachment(ticketId: string, file: File): Promise<Attachment> {
    return upload<Attachment>(`/api/v1/tickets/${ticketId}/attachments`, file);
  },

  downloadAttachment(ticketId: string, attachmentId: string): Promise<Blob> {
    return download(`/api/v1/tickets/${ticketId}/attachments/${attachmentId}`);
  },

  summary(signal?: AbortSignal): Promise<SummaryResponse> {
    return request<SummaryResponse>("/api/v1/analytics/summary", { signal });
  },

  sla(signal?: AbortSignal): Promise<SlaResponse> {
    return request<SlaResponse>("/api/v1/analytics/sla", { signal });
  },

  listUsers(): Promise<User[]> {
    return request<User[]>("/api/v1/users");
  },
};
