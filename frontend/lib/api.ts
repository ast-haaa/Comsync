import { APP_CONFIG } from "./config";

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
