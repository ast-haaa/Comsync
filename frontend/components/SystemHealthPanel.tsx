"use client";

import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Database, KeyRound, RefreshCw } from "lucide-react";

import { fetchBackendHealth, type HealthResponse } from "@/lib/api";
import { APP_CONFIG } from "@/lib/config";

export function SystemHealthPanel() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    let active = true;

    fetchBackendHealth()
      .then((data) => {
        if (!active) return;
        setHealth(data);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setHealth(null);
        setError(err instanceof Error ? err.message : "Unable to reach backend");
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  async function handleRecheck() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchBackendHealth();
      setHealth(data);
    } catch (err) {
      setHealth(null);
      setError(err instanceof Error ? err.message : "Unable to reach backend");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between border-b border-[#242424] pb-3">
        <div>
          <h2 className="text-sm font-medium text-[#F5F5F5]">Foundation Diagnostics</h2>
          <p className="mt-0.5 text-xs text-[#666666]">
            Live verification against {APP_CONFIG.apiBaseUrl}/health
          </p>
        </div>

        <button
          type="button"
          onClick={() => void handleRecheck()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-1.5 text-xs font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>{loading ? "Checking" : "Recheck"}</span>
        </button>
      </div>

      {error ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#0D0D0D] p-4">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#A1A1A1]" />
            <div className="space-y-1">
              <p className="text-sm font-medium text-[#F5F5F5]">Backend unreachable</p>
              <p className="text-xs text-[#A1A1A1]">{error}</p>
              <p className="pt-1 font-mono text-[11px] text-[#666666]">
                Start FastAPI: uvicorn app.main:app --reload --port 8000
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {health ? (
        <div className="divide-y divide-[#242424] rounded-[10px] border border-[#242424] bg-[#0D0D0D]">
          <div className="flex items-center justify-between px-4 py-3">
            <div className="flex items-center gap-2.5 text-xs text-[#A1A1A1]">
              <CheckCircle2 className="h-4 w-4 text-[#F5F5F5]" />
              <span>API Status</span>
            </div>
            <span className="font-mono text-xs text-[#F5F5F5]">
              {health.status} ({health.phase})
            </span>
          </div>

          <div className="flex items-center justify-between px-4 py-3">
            <div className="flex items-center gap-2.5 text-xs text-[#A1A1A1]">
              <Database className="h-4 w-4 text-[#F5F5F5]" />
              <span>SQLite Schema</span>
            </div>
            <span className="font-mono text-xs text-[#F5F5F5]">
              {health.database} ({health.tables.length} tables)
            </span>
          </div>

          <div className="flex items-center justify-between px-4 py-3">
            <div className="flex items-center gap-2.5 text-xs text-[#A1A1A1]">
              <KeyRound className="h-4 w-4 text-[#A1A1A1]" />
              <span>Gemini Live Key</span>
            </div>
            <span className="font-mono text-xs text-[#A1A1A1]">
              {health.voice_provider_configured ? "configured" : "not set (Phase 2)"}
            </span>
          </div>

          <div className="px-4 py-3">
            <p className="text-[11px] uppercase tracking-wider text-[#666666]">
              Initialized Tables
            </p>
            <p className="mt-1 font-mono text-xs text-[#A1A1A1]">
              {health.tables.length > 0 ? health.tables.join(", ") : "none"}
            </p>
          </div>
        </div>
      ) : null}

      {!health && !error && loading ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#0D0D0D] px-4 py-6 text-center text-xs text-[#A1A1A1]">
          Checking backend health...
        </div>
      ) : null}
    </div>
  );
}
