import { APP_CONFIG } from "./config";
import type { SessionRecord, ShiftMode, VoiceStatusSummary } from "@/types/voice";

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
    const detail = await response.text();
    throw new Error(detail || `Failed to create session (${response.status})`);
  }

  return (await response.json()) as SessionRecord;
}

export async function endVoiceSession(sessionId: string): Promise<void> {
  await fetch(`${APP_CONFIG.apiBaseUrl}/api/sessions/${encodeURIComponent(sessionId)}/end`, {
    method: "POST",
    keepalive: true,
  });
}
