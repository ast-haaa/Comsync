export type ShiftMode = "outgoing" | "incoming";

export type VoiceState =
  | "ready"
  | "connecting"
  | "listening"
  | "processing"
  | "speaking"
  | "awaiting_confirmation"
  | "action_completed"
  | "disconnected"
  | "error";

export type TaskStatus = "Open" | "In Progress" | "Resolved";
export type TaskPriority = "Low" | "Medium" | "High";

export type ProposalActionType =
  | "create_tasks"
  | "update_task"
  | "generate_handover";

export type ProposalStatus = "pending" | "confirmed" | "cancelled" | "failed";

export interface SessionRecord {
  id: string;
  display_name: string | null;
  mode: ShiftMode;
  started_at: string;
  ended_at: string | null;
}

export interface TranscriptEntry {
  id: string;
  speaker: "user" | "assistant";
  text: string;
  isFinal: boolean;
  timestamp: string;
}

export interface TaskRecord {
  id: number;
  title: string;
  description: string;
  location: string;
  asset_identifier: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  priority_reason: string | null;
  due_at: string | null;
  reported_by: string | null;
  assigned_to: string | null;
  resolution_notes: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface HandoverRecord {
  id: number;
  created_by: string | null;
  summary: string;
  task_references: number[];
  pending_tasks: Array<Record<string, unknown>>;
  completed_tasks: Array<Record<string, unknown>>;
  urgent_tasks: Array<Record<string, unknown>>;
  unresolved_questions: string[];
  is_demo: boolean;
  created_at: string;
}

export interface HandoverLatestPayload {
  handover: HandoverRecord | null;
  referenced_task_current_states: TaskRecord[];
  current_open_tasks: TaskRecord[];
  status_changes_since_handover: Array<{
    task_id: number;
    title: string;
    snapshot_status: string;
    current_status: string;
  }>;
}

export interface PendingProposal {
  proposal_id: string;
  session_id: string;
  action_type: ProposalActionType;
  validated_payload: Record<string, unknown>;
  confirmation_status: ProposalStatus;
  result_payload?: Record<string, unknown> | null;
  created_at: string;
  executing?: boolean;
  decision_message?: string;
}

export interface ProposalDecision {
  proposal_id: string;
  session_id: string;
  action_type: ProposalActionType;
  confirmation_status: ProposalStatus;
  already_processed: boolean;
  result: Record<string, unknown> | null;
  message: string;
}

export interface VoiceStatusSummary {
  configured: boolean;
  verified: boolean;
  configured_model: string;
  api_version?: string;
  voice_name?: string;
  available_live_models?: string[];
  error?: string | null;
}
