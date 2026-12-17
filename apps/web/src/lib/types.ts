/**
 * Types mirroring the API's Pydantic schemas.
 *
 * Hand-maintained rather than generated: the surface is small, and a generated
 * client would add a build step that can silently drift from a running server.
 * If the schemas change, these change with them — `npm run lint` catches the
 * fallout because the components are typed against this file.
 */

export type UserRole = "agent" | "supervisor" | "admin";
export type Priority = "low" | "medium" | "high" | "urgent";
export type TicketStatus =
  | "new"
  | "triaged"
  | "assigned"
  | "in_progress"
  | "waiting_customer"
  | "resolved"
  | "closed";

export type SlaStatus = "met" | "on_track" | "at_risk" | "breached";

export type TicketEventType =
  | "created"
  | "updated"
  | "status_changed"
  | "assigned"
  | "unassigned"
  | "prediction_created"
  | "prediction_overridden"
  | "comment_added"
  | "sla_breached"
  | "sla_at_risk";

export interface User {
  id: string;
  name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface SlaState {
  status: SlaStatus;
  deadline: string;
  minutes_remaining: number;
  policy_minutes: number;
}

export interface Prediction {
  id: string;
  predicted_intent: string;
  confidence: number;
  runner_up_intent: string | null;
  runner_up_confidence: number | null;
  is_low_confidence: boolean;
  model_version: string;
  created_at: string;
}

export interface PredictResponse {
  /** Null when the model is not confident enough to make a recommendation. */
  predicted_intent: string | null;
  /** The best guess, labelled as a suggestion whatever the confidence. */
  suggested_intent: string;
  confidence: number;
  runner_up_intent: string | null;
  runner_up_confidence: number | null;
  model_version: string;
  review_required: boolean;
  threshold: number;
}

export interface Attachment {
  id: string;
  ticket_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  uploaded_by_id: string | null;
  created_at: string;
}

export interface TicketEvent {
  id: string;
  ticket_id: string;
  actor_id: string | null;
  event_type: TicketEventType;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface Ticket {
  id: string;
  customer_id: string;
  subject: string;
  description: string;
  priority: Priority;
  status: TicketStatus;
  ai_suggested_priority: string | null;
  current_intent: string | null;
  assigned_agent_id: string | null;
  source: string;
  external_ref: string | null;
  sla_deadline: string;
  first_response_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
  sla: SlaState;
}

export interface TicketDetail extends Ticket {
  prediction: Prediction | null;
  events: TicketEvent[];
  attachments: Attachment[];
  is_overridden: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface StatusCount {
  status: TicketStatus;
  count: number;
}

export interface PriorityCount {
  priority: Priority;
  count: number;
}

export interface IntentCount {
  intent: string;
  count: number;
}

export interface DayCount {
  date: string;
  count: number;
}

export interface SummaryResponse {
  total_tickets: number;
  open_tickets: number;
  unresolved_low_confidence: number;
  by_status: StatusCount[];
  by_priority: PriorityCount[];
  top_intents: IntentCount[];
  volume_by_day: DayCount[];
  average_resolution_minutes: number | null;
  override_rate: number;
  predictions_last_24h: number;
  generated_at: string;
}

export interface SlaPriorityBreakdown {
  priority: Priority;
  open_tickets: number;
  breached: number;
  at_risk: number;
  compliance_rate: number;
}

export interface SlaResponse {
  open_tickets: number;
  breached_tickets: number;
  at_risk_tickets: number;
  met_tickets: number;
  compliance_rate: number;
  by_priority: SlaPriorityBreakdown[];
  generated_at: string;
}

export interface TicketFilters {
  status?: TicketStatus[];
  priority?: Priority[];
  intent?: string;
  assigned_agent_id?: string;
  unassigned?: boolean;
  sla_status?: "breached" | "at_risk" | "on_track" | "met" | "open";
  search?: string;
  sort?: string;
  limit?: number;
  offset?: number;
}
