export type ShiftMode = "outgoing" | "incoming";

export type VoiceState =
  | "ready"
  | "connecting"
  | "listening"
  | "processing"
  | "speaking"
  | "disconnected"
  | "error";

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

export interface VoiceStatusSummary {
  configured: boolean;
  verified: boolean;
  configured_model: string;
  api_version?: string;
  voice_name?: string;
  available_live_models?: string[];
  error?: string | null;
}
