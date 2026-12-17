"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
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

function buildDeduplicatedPending(handover: HandoverRecord): Array<{
  item: Record<string, unknown>;
  isUrgent: boolean;
}> {
  const urgentKeys = new Set(
    handover.urgent_tasks.map((task) => String(task.id ?? task.title ?? ""))
  );
  const urgentList = handover.urgent_tasks.map((item) => ({ item, isUrgent: true }));
  const nonUrgentPending = handover.pending_tasks
    .filter((item) => !urgentKeys.has(String(item.id ?? item.title ?? "")))
    .map((item) => ({ item, isUrgent: false }));
  return [...urgentList, ...nonUrgentPending];
}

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
        <p className="text-xs tabular-nums text-[#A1A1A1]">
          {handovers.length} saved handover{handovers.length === 1 ? "" : "s"}
        </p>
        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#242424] bg-[#111111] px-3 py-1.5 text-xs font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {liveChanges.length > 0 && latestInfo?.handover ? (
        <div className="rounded-xl border border-[#242424] bg-[#111111] p-4 text-xs">
          <p className="font-medium text-[#F5F5F5]">Updated since latest handover</p>
          <ul className="mt-1.5 space-y-1 text-[#A1A1A1]">
            {liveChanges.map((change) => (
              <li key={change.task_id}>
                {change.title}: {change.snapshot_status} →{" "}
                <span className="font-medium text-[#F5F5F5]">{change.current_status}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border border-[#242424] bg-[#111111] p-4 text-xs text-[#F5F5F5]"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-[#A1A1A1]" />
          <span>{error}</span>
        </div>
      ) : null}

      {loading && handovers.length === 0 ? (
        <div className="rounded-xl border border-[#242424] bg-[#111111] p-10 text-center text-xs text-[#A1A1A1]">
          Loading handovers...
        </div>
      ) : handovers.length === 0 ? (
        <section className="rounded-xl border border-[#242424] bg-[#111111] p-10 text-center">
          <p className="text-sm font-medium text-[#F5F5F5]">No handovers saved yet</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#A1A1A1]">
            Complete an outgoing conversation with Relay and confirm saving a handover snapshot.
          </p>
        </section>
      ) : (
        <div className="divide-y divide-[#242424] overflow-hidden rounded-xl border border-[#242424] bg-[#111111]">
          {handovers.map((handover) => {
            const isExpanded = expandedId === handover.id;
            const pendingItems = buildDeduplicatedPending(handover);

            return (
              <div key={handover.id}>
                <button
                  type="button"
                  onClick={() => setExpandedId(isExpanded ? null : handover.id)}
                  aria-expanded={isExpanded}
                  className="flex w-full items-start justify-between gap-4 px-5 py-4 text-left transition-colors hover:bg-[#181818]"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    {isExpanded ? (
                      <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-[#A1A1A1]" />
                    ) : (
                      <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-[#A1A1A1]" />
                    )}
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="font-medium text-[#F5F5F5]">
                          {formatDateTimeIST(handover.created_at, DEFAULT_TIMEZONE)}
                        </span>
                        <span className="text-[#A1A1A1]">
                          ·{" "}
                          {handover.created_by
                            ? `Reported by ${handover.created_by}`
                            : "Unspecified reporter"}
                        </span>
                      </div>
                      <p className="line-clamp-2 text-xs text-[#A1A1A1]">
                        {handover.summary}
                      </p>
                    </div>
                  </div>

                  <div className="shrink-0 text-right text-xs tabular-nums text-[#A1A1A1]">
                    <span>{pendingItems.length} pending</span>
                    <span className="mx-1.5 text-[#666666]">·</span>
                    <span>{handover.completed_tasks.length} done</span>
                  </div>
                </button>

                {isExpanded ? (
                  <div className="space-y-4 border-t border-[#242424] bg-[#0D0D0D] px-5 py-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <p className="max-w-2xl text-sm leading-relaxed text-[#F5F5F5]">
                        {handover.summary}
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleCopy(handover)}
                          className="inline-flex items-center gap-1.5 rounded-md border border-[#242424] bg-[#111111] px-2.5 py-1 text-xs text-[#F5F5F5] hover:bg-[#181818]"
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
                          className="inline-flex items-center gap-1.5 rounded-md border border-[#242424] bg-[#111111] px-2.5 py-1 text-xs text-[#F5F5F5] hover:bg-[#181818]"
                        >
                          <Download className="h-3.5 w-3.5" />
                          <span>Download</span>
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      {/* Pending work (urgent flagged once without duplicating) */}
                      <div className="rounded-xl border border-[#242424] bg-[#111111] p-4">
                        <p className="text-xs font-medium text-[#F5F5F5]">
                          Pending work ({pendingItems.length})
                        </p>
                        {pendingItems.length === 0 ? (
                          <p className="mt-2.5 text-xs text-[#666666]">No pending items.</p>
                        ) : (
                          <ul className="mt-2.5 divide-y divide-[#242424] text-xs">
                            {pendingItems.map(({ item, isUrgent }, idx) => (
                              <li key={idx} className="space-y-0.5 py-2.5 first:pt-0 last:pb-0">
                                <div className="flex items-start justify-between gap-2">
                                  <span className="inline-flex items-center gap-1.5 font-medium text-[#F5F5F5]">
                                    <Circle className="h-3 w-3 shrink-0 text-[#A1A1A1]" />
                                    <span>{String(item.title ?? "")}</span>
                                  </span>
                                  <span className="shrink-0 text-[11px] text-[#A1A1A1]">
                                    {isUrgent ? "Urgent" : String(item.priority ?? "")}
                                  </span>
                                </div>
                                <p className="pl-4.5 text-[11px] text-[#A1A1A1]">
                                  {String(item.location ?? "")}
                                  {item.asset_identifier
                                    ? ` · ${String(item.asset_identifier)}`
                                    : ""}
                                  {item.due_at
                                    ? ` · Due ${formatDateTimeIST(String(item.due_at), DEFAULT_TIMEZONE)}`
                                    : ""}
                                </p>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      {/* Completed work */}
                      <div className="rounded-xl border border-[#242424] bg-[#111111] p-4">
                        <p className="text-xs font-medium text-[#F5F5F5]">
                          Completed work ({handover.completed_tasks.length})
                        </p>
                        {handover.completed_tasks.length === 0 ? (
                          <p className="mt-2.5 text-xs text-[#666666]">
                            No completed items in snapshot.
                          </p>
                        ) : (
                          <ul className="mt-2.5 divide-y divide-[#242424] text-xs">
                            {handover.completed_tasks.map((task, idx) => (
                              <li key={idx} className="space-y-0.5 py-2.5 first:pt-0 last:pb-0">
                                <p className="inline-flex items-center gap-1.5 font-medium text-[#A1A1A1]">
                                  <CheckCircle2 className="h-3 w-3 shrink-0 text-[#A1A1A1]" />
                                  <span>{String(task.title ?? "")}</span>
                                </p>
                                {task.resolution_notes ? (
                                  <p className="pl-4.5 text-[11px] text-[#666666]">
                                    {String(task.resolution_notes)}
                                  </p>
                                ) : null}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>

                    {handover.unresolved_questions.length > 0 ? (
                      <div className="rounded-xl border border-[#242424] bg-[#111111] p-4">
                        <p className="text-xs font-medium text-[#F5F5F5]">
                          Unresolved questions ({handover.unresolved_questions.length})
                        </p>
                        <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-[#A1A1A1]">
                          {handover.unresolved_questions.map((question, idx) => (
                            <li key={idx}>{question}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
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
