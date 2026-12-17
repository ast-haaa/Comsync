"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  RefreshCw,
} from "lucide-react";

import { fetchHandovers, fetchLatestHandover } from "@/lib/api";
import {
  DEFAULT_TIMEZONE,
  formatDateTimeIST,
  formatHandoverPlainText,
} from "@/lib/format";
import type { HandoverLatestPayload, HandoverRecord } from "@/types/voice";

export function HandoversView() {
  const [handovers, setHandovers] = useState<HandoverRecord[]>([]);
  const [latestInfo, setLatestInfo] = useState<HandoverLatestPayload | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [listData, latestData] = await Promise.all([
        fetchHandovers(),
        fetchLatestHandover(),
      ]);
      setHandovers(listData);
      setLatestInfo(latestData);
      setExpandedId((prev) => prev ?? (listData[0]?.id ?? null));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load handovers.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([fetchHandovers(), fetchLatestHandover()])
      .then(([listData, latestData]) => {
        if (!active) return;
        setHandovers(listData);
        setLatestInfo(latestData);
        setExpandedId(listData[0]?.id ?? null);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load handovers.");
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleCopy(handover: HandoverRecord) {
    try {
      await navigator.clipboard.writeText(
        formatHandoverPlainText(handover, DEFAULT_TIMEZONE)
      );
      setCopiedId(handover.id);
      window.setTimeout(() => {
        setCopiedId((curr) => (curr === handover.id ? null : curr));
      }, 1800);
    } catch {
      setError("Clipboard access unavailable in this browser.");
    }
  }

  function handleDownload(handover: HandoverRecord) {
    const content = formatHandoverPlainText(handover, DEFAULT_TIMEZONE);
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `shiftrelay-handover-${handover.id}.txt`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  const liveChanges = latestInfo?.status_changes_since_handover || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-xs text-[#A8A8A8]">
          {handovers.length} saved snapshot{handovers.length === 1 ? "" : "s"}
        </p>
        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#323232] bg-[#101010] px-3 py-1.5 text-xs font-medium text-[#FFFFFF] transition-colors hover:bg-[#1A1A1A] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {liveChanges.length > 0 && latestInfo?.handover ? (
        <div className="rounded-[12px] border border-[#343434] bg-[#0B0B0B] p-4 text-xs">
          <p className="font-medium text-[#FFFFFF]">
            Live database updates since Handover #{latestInfo.handover.id}
          </p>
          <ul className="mt-1.5 space-y-1 text-[#D0D0D0]">
            {liveChanges.map((change) => (
              <li key={change.task_id} className="font-mono text-[11px]">
                #{change.task_id} {change.title}: {change.snapshot_status} →{" "}
                <span className="font-semibold text-[#FFFFFF]">
                  {change.current_status}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-[12px] border border-[#343434] bg-[#101010] p-4 text-xs text-[#FFFFFF]"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-[#D0D0D0]" />
          <span>{error}</span>
        </div>
      ) : null}

      {loading && handovers.length === 0 ? (
        <div className="rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-10 text-center text-xs text-[#D0D0D0]">
          Loading handover history...
        </div>
      ) : handovers.length === 0 ? (
        <section className="rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-10 text-center">
          <p className="text-sm font-medium text-[#FFFFFF]">No handover snapshots yet</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#C4C4C4]">
            Complete an outgoing shift conversation with Relay and confirm generating a
            handover snapshot.
          </p>
        </section>
      ) : (
        <div className="divide-y divide-[#282828] rounded-[12px] border border-[#2C2C2C] bg-[#101010] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
          {handovers.map((handover) => {
            const isExpanded = expandedId === handover.id;
            return (
              <div key={handover.id}>
                <button
                  type="button"
                  onClick={() => setExpandedId(isExpanded ? null : handover.id)}
                  aria-expanded={isExpanded}
                  className="flex w-full items-start justify-between gap-4 px-5 py-4 text-left transition-colors hover:bg-[#171717]"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    {isExpanded ? (
                      <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-[#D4D4D4]" />
                    ) : (
                      <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-[#D4D4D4]" />
                    )}
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-semibold text-[#FFFFFF]">
                          Handover #{handover.id}
                        </span>
                        <span className="text-xs text-[#D0D0D0]">
                          {handover.created_by ? `by ${handover.created_by}` : "Unspecified reporter"}
                        </span>
                        {handover.is_demo ? (
                          <span className="rounded border border-[#343434] bg-[#0B0B0B] px-1.5 py-0.5 font-mono text-[10px] text-[#A2A2A2]">
                            Demo
                          </span>
                        ) : null}
                      </div>
                      <p className="line-clamp-2 text-xs text-[#C8C8C8]">
                        {handover.summary}
                      </p>
                    </div>
                  </div>

                  <div className="shrink-0 text-right">
                    <p className="font-mono text-[11px] tabular-nums text-[#D4D4D4]">
                      {formatDateTimeIST(handover.created_at, DEFAULT_TIMEZONE)}
                    </p>
                    <p className="mt-1 font-mono text-[11px] tabular-nums text-[#A2A2A2]">
                      {handover.pending_tasks.length} pending ·{" "}
                      {handover.completed_tasks.length} done ·{" "}
                      {handover.urgent_tasks.length} urgent
                    </p>
                  </div>
                </button>

                {isExpanded ? (
                  <div className="space-y-4 border-t border-[#282828] bg-[#0B0B0B] px-5 py-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                        Snapshot Details (Asia/Kolkata)
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleCopy(handover)}
                          className="inline-flex items-center gap-1.5 rounded-md border border-[#343434] bg-[#141414] px-2.5 py-1 text-xs text-[#FFFFFF] hover:bg-[#1E1E1E]"
                        >
                          {copiedId === handover.id ? (
                            <Check className="h-3.5 w-3.5" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" />
                          )}
                          <span>{copiedId === handover.id ? "Copied" : "Copy text"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDownload(handover)}
                          className="inline-flex items-center gap-1.5 rounded-md border border-[#343434] bg-[#141414] px-2.5 py-1 text-xs text-[#FFFFFF] hover:bg-[#1E1E1E]"
                        >
                          <Download className="h-3.5 w-3.5" />
                          <span>Download .txt</span>
                        </button>
                      </div>
                    </div>

                    <div className="rounded-lg border border-[#2C2C2C] bg-[#121212] p-4">
                      <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                        Summary
                      </p>
                      <p className="mt-1.5 text-sm leading-relaxed text-[#FFFFFF]">
                        {handover.summary}
                      </p>
                    </div>

                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      <div className="rounded-lg border border-[#2C2C2C] bg-[#121212] p-4">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                          Urgent Issues ({handover.urgent_tasks.length})
                        </p>
                        {handover.urgent_tasks.length === 0 ? (
                          <p className="mt-2 text-xs text-[#9A9A9A]">None</p>
                        ) : (
                          <ul className="mt-2 space-y-2 text-xs">
                            {handover.urgent_tasks.map((task, idx) => (
                              <li
                                key={idx}
                                className="rounded-md border border-[#2A2A2A] bg-[#0B0B0B] p-2.5"
                              >
                                <p className="font-medium text-[#FFFFFF]">
                                  #{String(task.id ?? "")} · {String(task.title ?? "")}
                                </p>
                                <p className="mt-0.5 text-[11px] text-[#C8C8C8]">
                                  {String(task.location ?? "")}
                                  {task.asset_identifier
                                    ? ` · ${String(task.asset_identifier)}`
                                    : ""}
                                  {task.due_at
                                    ? ` · Due ${formatDateTimeIST(
                                        String(task.due_at),
                                        DEFAULT_TIMEZONE
                                      )}`
                                    : ""}
                                </p>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      <div className="rounded-lg border border-[#2C2C2C] bg-[#121212] p-4">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                          Pending Work ({handover.pending_tasks.length})
                        </p>
                        {handover.pending_tasks.length === 0 ? (
                          <p className="mt-2 text-xs text-[#9A9A9A]">None</p>
                        ) : (
                          <ul className="mt-2 space-y-2 text-xs">
                            {handover.pending_tasks.map((task, idx) => (
                              <li
                                key={idx}
                                className="rounded-md border border-[#2A2A2A] bg-[#0B0B0B] p-2.5"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="font-medium text-[#FFFFFF]">
                                    #{String(task.id ?? "")} · {String(task.title ?? "")}
                                  </span>
                                  <span className="font-mono text-[10px] text-[#D4D4D4]">
                                    {String(task.priority ?? "")}
                                  </span>
                                </div>
                                <p className="mt-0.5 text-[11px] text-[#C8C8C8]">
                                  {String(task.location ?? "")}
                                  {task.asset_identifier
                                    ? ` · ${String(task.asset_identifier)}`
                                    : ""}
                                </p>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      <div className="rounded-lg border border-[#2C2C2C] bg-[#121212] p-4">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                          Completed Work ({handover.completed_tasks.length})
                        </p>
                        {handover.completed_tasks.length === 0 ? (
                          <p className="mt-2 text-xs text-[#9A9A9A]">None</p>
                        ) : (
                          <ul className="mt-2 space-y-2 text-xs">
                            {handover.completed_tasks.map((task, idx) => (
                              <li
                                key={idx}
                                className="rounded-md border border-[#2A2A2A] bg-[#0B0B0B] p-2.5"
                              >
                                <p className="font-medium text-[#FFFFFF]">
                                  #{String(task.id ?? "")} · {String(task.title ?? "")}
                                </p>
                                {task.resolution_notes ? (
                                  <p className="mt-0.5 text-[11px] text-[#C8C8C8]">
                                    {String(task.resolution_notes)}
                                  </p>
                                ) : null}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      <div className="rounded-lg border border-[#2C2C2C] bg-[#121212] p-4">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                          Unresolved Questions ({handover.unresolved_questions.length})
                        </p>
                        {handover.unresolved_questions.length === 0 ? (
                          <p className="mt-2 text-xs text-[#9A9A9A]">None</p>
                        ) : (
                          <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs text-[#D0D0D0]">
                            {handover.unresolved_questions.map((question, idx) => (
                              <li key={idx}>{question}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
