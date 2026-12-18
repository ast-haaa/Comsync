import { APP_CONFIG } from "./config";
import type {
  HandoverLatestPayload,
  HandoverRecord,
  ProposalDecision,
  SessionRecord,
  ShiftMode,
  TaskPriority,
  TaskRecord,
  TaskStatus,
  VoiceStatusSummary,
} from "@/types/voice";

export interface HealthResponse {
  status: string;
  service: string;
  phase: string;
  database: string;
  schema_ready: boolean;
  tables: string[];
  voice_provider_configured: boolean;
  voice_model: string | null;
  timezone: string;
  timestamp_utc: string;
}

async function parseErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = (await response.json()) as { detail?: string };
    if (data?.detail) {
      return data.detail;
    }
  } catch {
    // Fallback to plain text
  }
  return fallback;
}

export async function fetchBackendHealth(): Promise<HealthResponse> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/health`, {
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`);
  }

  return (await response.json()) as HealthResponse;
}

export async function fetchVoiceStatus(): Promise<VoiceStatusSummary> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/api/voice/status`, {
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`Voice status check failed with status ${response.status}`);
  }
  return (await response.json()) as VoiceStatusSummary;
}

export async function createVoiceSession(
  mode: ShiftMode,
  displayName?: string
): Promise<SessionRecord> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode,
      display_name: displayName?.trim() || null,
    }),
  });

  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Failed to create session (${response.status})`));
  }

  return (await response.json()) as SessionRecord;
}

export async function endVoiceSession(sessionId: string): Promise<void> {
  await fetch(`${APP_CONFIG.apiBaseUrl}/api/sessions/${encodeURIComponent(sessionId)}/end`, {
    method: "POST",
    keepalive: true,
  });
}

export async function fetchTasks(params?: {
  status?: TaskStatus;
  priority?: TaskPriority;
  location?: string;
  q?: string;
}): Promise<TaskRecord[]> {
  const search = new URLSearchParams();
  if (params?.status) search.set("status", params.status);
  if (params?.priority) search.set("priority", params.priority);
  if (params?.location) search.set("location", params.location);
  if (params?.q) search.set("q", params.q);

  const query = search.toString();
  const url = `${APP_CONFIG.apiBaseUrl}/api/tasks${query ? `?${query}` : ""}`;
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Failed to fetch tasks (${response.status})`));
  }
  return (await response.json()) as TaskRecord[];
}

export async function patchTask(
  taskId: number,
  updates: {
    title?: string;
    status?: TaskStatus;
    priority?: TaskPriority;
    assigned_to?: string | null;
    description?: string;
    resolution_notes?: string | null;
  }
): Promise<TaskRecord> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/api/tasks/${taskId}`, {
    method: "PATCH",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(updates),
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Failed to update task #${taskId}`));
  }
  return (await response.json()) as TaskRecord;
}

export async function fetchHandovers(): Promise<HandoverRecord[]> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/api/handovers`, {
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, `Failed to fetch handovers (${response.status})`));
  }
  return (await response.json()) as HandoverRecord[];
}

export async function fetchLatestHandover(): Promise<HandoverLatestPayload> {
  const response = await fetch(`${APP_CONFIG.apiBaseUrl}/api/handovers/latest`, {
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Failed to fetch latest handover (${response.status})`)
    );
  }
  return (await response.json()) as HandoverLatestPayload;
}

export async function confirmProposalApi(proposalId: string): Promise<ProposalDecision> {
  const response = await fetch(
    `${APP_CONFIG.apiBaseUrl}/api/proposals/${encodeURIComponent(proposalId)}/confirm`,
    { method: "POST" }
  );
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Failed to confirm proposal."));
  }
  return (await response.json()) as ProposalDecision;
}

export async function cancelProposalApi(proposalId: string): Promise<ProposalDecision> {
  const response = await fetch(
    `${APP_CONFIG.apiBaseUrl}/api/proposals/${encodeURIComponent(proposalId)}/cancel`,
    { method: "POST" }
  );
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Failed to cancel proposal."));
  }
  return (await response.json()) as ProposalDecision;
}
