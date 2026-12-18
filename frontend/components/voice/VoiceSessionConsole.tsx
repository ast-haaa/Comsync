"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ClipboardCheck,
  Info,
  Loader2,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
  RefreshCw,
  RotateCcw,
  Send,
  Volume2,
  X,
} from "lucide-react";

import { AudioWaveform } from "@/components/voice/AudioWaveform";
import { useVoiceSession } from "@/hooks/useVoiceSession";
import {
  fetchBackendHealth,
  fetchLatestHandover,
  fetchTasks,
  type HealthResponse,
} from "@/lib/api";
import {
  DEFAULT_TIMEZONE,
  formatDateTimeIST,
  formatShortTimeIST,
} from "@/lib/format";
import type {
  HandoverLatestPayload,
  PendingProposal,
  ShiftMode,
  TaskRecord,
  VoiceState,
} from "@/types/voice";

const STATE_LABELS: Record<VoiceState, string> = {
  ready: "Ready",
  connecting: "Connecting",
  listening: "Listening",
  processing: "Thinking",
  speaking: "Speaking",
  awaiting_confirmation: "Awaiting confirmation",
  action_completed: "Saved",
  disconnected: "Disconnected",
  error: "Error",
};

function formatTimer(seconds: number): string {
  const mins = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const secs = (seconds % 60).toString().padStart(2, "0");
  return `${mins}:${secs}`;
}

function StateIcon({
  state,
  isMuted,
  isSaving,
}: {
  state: VoiceState;
  isMuted: boolean;
  isSaving: boolean;
}) {
  if (state === "connecting" || state === "processing" || isSaving) {
    return <Loader2 className="h-3.5 w-3.5 animate-spin text-[#F5F5F5]" />;
  }
  if (state === "speaking") {
    return <Volume2 className="h-3.5 w-3.5 text-[#F5F5F5]" />;
  }
  if (state === "awaiting_confirmation") {
    return <ClipboardCheck className="h-3.5 w-3.5 text-[#F5F5F5]" />;
  }
  if (state === "action_completed") {
    return <CheckCircle2 className="h-3.5 w-3.5 text-[#F5F5F5]" />;
  }
  if (state === "listening") {
    return isMuted ? (
      <MicOff className="h-3.5 w-3.5 text-[#A1A1A1]" />
    ) : (
      <Radio className="h-3.5 w-3.5 text-[#F5F5F5]" />
    );
  }
  if (state === "error") {
    return <AlertCircle className="h-3.5 w-3.5 text-[#F5F5F5]" />;
  }
  return <Mic className="h-3.5 w-3.5 text-[#A1A1A1]" />;
}

function getProposedTasksList(proposal: PendingProposal): Array<Record<string, unknown>> {
  return Array.isArray(proposal.validated_payload?.tasks)
    ? (proposal.validated_payload.tasks as Array<Record<string, unknown>>)
    : [];
}

function getProposalHeading(proposal: PendingProposal): string {
  if (proposal.action_type === "create_tasks") {
    const count = getProposedTasksList(proposal).length;
    return count > 1 ? `Confirm ${count} tasks` : "Confirm task";
  }
  if (proposal.action_type === "update_task") {
    const updates = proposal.validated_payload?.updates as Record<string, unknown> | undefined;
    if (updates?.assigned_to) {
      const batch = proposal.validated_payload?.tasks;
      if (Array.isArray(batch) && batch.length > 1) {
        return `Confirm assigning ${batch.length} tasks`;
      }
      return "Confirm task assignment";
    }
    return "Confirm task update";
  }
  return "Confirm handover";
}

function getActivityLabel(proposal: PendingProposal): string {
  if (proposal.action_type === "create_tasks") {
    const count = getProposedTasksList(proposal).length;
    return count > 1 ? `Add ${count} tasks` : "New task";
  }
  if (proposal.action_type === "update_task") {
    const updates = proposal.validated_payload?.updates as Record<string, unknown> | undefined;
    return updates?.assigned_to ? "Assign task" : "Update task";
  }
  return "Shift handover";
}

function getConfirmedHeadline(proposal: PendingProposal): string {
  if (proposal.action_type === "create_tasks") {
    const count = getProposedTasksList(proposal).length;
    return count > 1 ? `${count} tasks saved` : "Task saved";
  }
  if (proposal.action_type === "update_task") {
    return "Task updated";
  }
  return "Handover saved";
}

function getConfirmedActionLink(proposal: PendingProposal): { href: string; label: string } {
  if (proposal.action_type === "generate_handover") {
    return { href: "/handovers", label: "View handover" };
  }
  const tasksCount = getProposedTasksList(proposal).length;
  return {
    href: "/tasks",
    label: tasksCount > 1 ? "View tasks" : "View task",
  };
}

function formatReadableUpdates(updates: Record<string, unknown> | undefined): string[] {
  if (!updates) return [];
  const rows: string[] = [];
  if (updates.title) rows.push(`Title: ${String(updates.title)}`);
  if (updates.assigned_to) rows.push(`Assign to: ${String(updates.assigned_to)}`);
  if (updates.status) rows.push(`Status: ${String(updates.status)}`);
  if (updates.priority) rows.push(`Priority: ${String(updates.priority)}`);
  if (updates.description) rows.push(`Details: ${String(updates.description)}`);
  if (updates.resolution_notes) rows.push(`Notes: ${String(updates.resolution_notes)}`);
  return rows;
}

function ActivityStatusLabel({ proposal }: { proposal: PendingProposal }) {
  if (proposal.executing) {
    return <span className="text-xs text-[#F5F5F5]">Saving...</span>;
  }
  if (proposal.confirmation_status === "pending") {
    return <span className="text-xs text-[#F5F5F5]">Awaiting confirmation</span>;
  }
  if (proposal.confirmation_status === "confirmed") {
    return <span className="text-xs text-[#A1A1A1]">Saved</span>;
  }
  if (proposal.confirmation_status === "cancelled") {
    return <span className="text-xs text-[#666666]">Cancelled</span>;
  }
  return <span className="text-xs text-[#F5F5F5]">Failed</span>;
}

function InlineConfirmationCard({
  proposal,
  displayTimezone,
  onConfirm,
  onCancel,
}: {
  proposal: PendingProposal;
  displayTimezone: string;
  onConfirm: (id: string) => void;
  onCancel: (id: string) => void;
}) {
  const tasksList = getProposedTasksList(proposal);
  const isPending = proposal.confirmation_status === "pending";
  const isConfirmed = proposal.confirmation_status === "confirmed";
  const isFailed = proposal.confirmation_status === "failed";
  const isCancelled = proposal.confirmation_status === "cancelled";

  if (isCancelled && proposal.decision_message === "Updated with newer details.") {
    return null;
  }

  if (isCancelled) {
    return (
      <div className="animate-card-in rounded-xl border border-[#242424] bg-[#0D0D0D] px-4 py-3 text-xs text-[#A1A1A1]">
        Proposal cancelled.
      </div>
    );
  }

  if (isConfirmed) {
    return null;
  }

  const updateRows = formatReadableUpdates(
    proposal.validated_payload?.updates as Record<string, unknown> | undefined
  );
  const updateDueAt = (proposal.validated_payload?.updates as Record<string, unknown> | undefined)
    ?.due_at;

  return (
    <div
      role="region"
      aria-label={getProposalHeading(proposal)}
      className="animate-card-in space-y-3.5 rounded-xl border border-[#343434] bg-[#111111] p-4"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-[#F5F5F5]">
          {getProposalHeading(proposal)}
        </h3>
        {proposal.executing ? (
          <span className="inline-flex items-center gap-1.5 text-xs text-[#A1A1A1]">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>Saving...</span>
          </span>
        ) : null}
      </div>

      {proposal.action_type === "create_tasks" && tasksList.length > 0 ? (
        <div className="divide-y divide-[#242424] rounded-lg border border-[#242424] bg-[#0D0D0D]">
          {tasksList.map((task, idx) => (
            <div key={idx} className="space-y-1 px-3.5 py-2.5 text-xs">
              <div className="flex items-start justify-between gap-3">
                <p className="font-medium text-[#F5F5F5]">{String(task.title || "")}</p>
                <span className="shrink-0 text-[11px] text-[#A1A1A1]">
                  {String(task.priority || "Medium")}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] text-[#A1A1A1]">
                <span>{String(task.location || "Unspecified location")}</span>
                {task.asset_identifier ? (
                  <>
                    <span className="text-[#666666]">·</span>
                    <span>{String(task.asset_identifier)}</span>
                  </>
                ) : null}
                {task.due_at ? (
                  <>
                    <span className="text-[#666666]">·</span>
                    <span className="text-[#F5F5F5]">
                      Due {formatDateTimeIST(String(task.due_at), displayTimezone)}
                    </span>
                  </>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {proposal.action_type === "update_task" ? (
        <div className="space-y-1.5 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2.5 text-xs">
          {Array.isArray(proposal.validated_payload?.tasks) &&
          (proposal.validated_payload.tasks as Array<Record<string, unknown>>).length > 0 ? (
            <div className="divide-y divide-[#242424]">
              {(proposal.validated_payload.tasks as Array<Record<string, unknown>>).map(
                (item, idx) => (
                  <div key={idx} className="py-1.5 first:pt-0 last:pb-0">
                    <p className="font-medium text-[#F5F5F5]">{String(item.title || "")}</p>
                    <p className="text-[11px] text-[#A1A1A1]">
                      {String(item.location || "—")}
                      {item.asset_identifier ? ` · ${String(item.asset_identifier)}` : ""}
                      {item.priority ? ` · ${String(item.priority)}` : ""}
                    </p>
                  </div>
                )
              )}
            </div>
          ) : (
            <>
              <p className="font-medium text-[#F5F5F5]">
                {String(proposal.validated_payload?.task_title || "Existing task")}
              </p>
              <p className="text-[11px] text-[#A1A1A1]">
                {String(proposal.validated_payload?.location || "")}
                {proposal.validated_payload?.asset_identifier
                  ? ` · ${String(proposal.validated_payload.asset_identifier)}`
                  : ""}
              </p>
            </>
          )}
          {updateRows.length > 0 || updateDueAt ? (
            <div className="space-y-0.5 pt-1 text-[11px] text-[#F5F5F5]">
              {updateRows.map((row, idx) => (
                <p key={idx}>{row}</p>
              ))}
              {updateDueAt ? (
                <p>Deadline: {formatDateTimeIST(String(updateDueAt), displayTimezone)}</p>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {proposal.action_type === "generate_handover" ? (
        <div className="rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2.5 text-xs leading-relaxed text-[#F5F5F5]">
          {String(proposal.validated_payload?.summary || "")}
        </div>
      ) : null}

      {isFailed ? (
        <div className="space-y-2.5">
          <p className="flex items-start gap-2 rounded-lg border border-[#343434] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5]">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#A1A1A1]" />
            <span>
              {proposal.decision_message || "Could not save right now. Try again."}
            </span>
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={Boolean(proposal.executing)}
              onClick={() => void onConfirm(proposal.proposal_id)}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-[#F5F5F5] px-4 py-2 text-xs font-semibold text-[#080808] transition-colors hover:bg-[#E2E2E2] disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Retry save</span>
            </button>
            <button
              type="button"
              disabled={Boolean(proposal.executing)}
              onClick={() => void onCancel(proposal.proposal_id)}
              className="rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2 text-xs font-medium text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}

      {isPending ? (
        <div className="space-y-2">
          <button
            type="button"
            disabled={Boolean(proposal.executing)}
            onClick={() => void onConfirm(proposal.proposal_id)}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-4 py-2.5 text-sm font-semibold text-[#080808] transition-colors hover:bg-[#E2E2E2] disabled:opacity-55"
          >
            {proposal.executing ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Saving...</span>
              </>
            ) : (
              <>
                <Check className="h-4 w-4" />
                <span>Confirm &amp; save</span>
              </>
            )}
          </button>

          <div className="flex items-center justify-between gap-2 px-0.5">
            <span className="text-[11px] text-[#666666]">
              Say &quot;Yes&quot; or confirm above.
            </span>
            <button
              type="button"
              disabled={Boolean(proposal.executing)}
              onClick={() => void onCancel(proposal.proposal_id)}
              className="text-xs font-medium text-[#A1A1A1] transition-colors hover:text-[#F5F5F5] disabled:opacity-45"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function VoiceSessionConsole() {
  const [mode, setMode] = useState<ShiftMode>("outgoing");
  const [displayName, setDisplayName] = useState<string>("");
  const [textInput, setTextInput] = useState<string>("");
  const [activeTab, setActiveTab] = useState<"conversation" | "handover">("conversation");
  const [diagnosticsOpen, setDiagnosticsOpen] = useState<boolean>(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [liveTasks, setLiveTasks] = useState<TaskRecord[]>([]);
  const [latestHandover, setLatestHandover] = useState<HandoverLatestPayload | null>(null);
  const [refreshingOps, setRefreshingOps] = useState<boolean>(false);
  const conversationEndRef = useRef<HTMLDivElement | null>(null);

  const refreshOperationalState = useCallback(() => {
    setRefreshingOps(true);
    Promise.allSettled([fetchBackendHealth(), fetchTasks(), fetchLatestHandover()])
      .then(([healthRes, tasksRes, handoverRes]) => {
        if (healthRes.status === "fulfilled") {
          setHealth(healthRes.value);
          setHealthError(null);
        } else {
          setHealthError(
            healthRes.reason instanceof Error
              ? healthRes.reason.message
              : "Backend unavailable"
          );
        }
        if (tasksRes.status === "fulfilled") {
          setLiveTasks(tasksRes.value);
        }
        if (handoverRes.status === "fulfilled") {
          setLatestHandover(handoverRes.value);
        }
      })
      .finally(() => {
        setRefreshingOps(false);
      });
  }, []);

  const {
    voiceState,
    session,
    isMuted,
    audioLevel,
    elapsedSeconds,
    transcript,
    proposals,
    errorMessage,
    warningMessage,
    activeModel,
    isSessionActive,
    startSession,
    toggleMute,
    sendTextFallback,
    confirmProposal,
    cancelProposal,
    endSession,
  } = useVoiceSession(refreshOperationalState);

  useEffect(() => {
    let active = true;
    Promise.allSettled([fetchBackendHealth(), fetchTasks(), fetchLatestHandover()]).then(
      ([healthRes, tasksRes, handoverRes]) => {
        if (!active) return;
        if (healthRes.status === "fulfilled") {
          setHealth(healthRes.value);
          setHealthError(null);
        } else {
          setHealthError(
            healthRes.reason instanceof Error
              ? healthRes.reason.message
              : "Backend unavailable"
          );
        }
        if (tasksRes.status === "fulfilled") {
          setLiveTasks(tasksRes.value);
        }
        if (handoverRes.status === "fulfilled") {
          setLatestHandover(handoverRes.value);
        }
      }
    );

    return () => {
      active = false;
    };
  }, []);

  const latestProposalKey = proposals[0]
    ? `${proposals[0].proposal_id}:${proposals[0].confirmation_status}:${Boolean(proposals[0].executing)}`
    : "";

  useEffect(() => {
    if (activeTab === "conversation") {
      conversationEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [activeTab, transcript, latestProposalKey]);

  function handleSendText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sendTextFallback(textInput)) {
      setTextInput("");
    }
  }

  const displayTimezone = health?.timezone || DEFAULT_TIMEZONE;
  const pendingProposals = proposals.filter((p) => p.confirmation_status === "pending");
  const isSavingProposal = proposals.some((p) => Boolean(p.executing));
  const openTasks = liveTasks.filter((t) => t.status !== "Resolved");
  const orderedProposals = [...proposals].reverse();

  const statusText = isSavingProposal
    ? "Saving"
    : voiceState === "listening" && isMuted
      ? "Muted"
      : STATE_LABELS[voiceState];

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Panel: Voice Control */}
      <section
        aria-label="Voice interface"
        className="flex flex-col justify-between rounded-xl border border-[#242424] bg-[#111111] p-5 lg:col-span-5 lg:h-[calc(100vh-10.5rem)] lg:min-h-[480px] lg:max-h-[640px]"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-semibold text-[#F5F5F5]">Relay</span>
            <div className="inline-flex items-center gap-1.5 rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1">
              <StateIcon state={voiceState} isMuted={isMuted} isSaving={isSavingProposal} />
              <span className="text-xs font-medium text-[#F5F5F5]">{statusText}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-1 rounded-lg border border-[#242424] bg-[#0D0D0D] p-1">
            {(["outgoing", "incoming"] as const).map((option) => {
              const selected = mode === option;
              return (
                <button
                  key={option}
                  type="button"
                  disabled={isSessionActive}
                  onClick={() => setMode(option)}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium capitalize transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
                    selected
                      ? "bg-[#F5F5F5] text-[#080808]"
                      : "text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5]"
                  }`}
                >
                  {option}
                </button>
              );
            })}
          </div>

          <input
            id="employee-name"
            type="text"
            aria-label="Employee name (optional)"
            value={displayName}
            disabled={isSessionActive}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Your name (optional)"
            maxLength={80}
            className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5] placeholder-[#666666] outline-none transition-colors focus:border-[#F5F5F5] disabled:cursor-not-allowed disabled:opacity-60"
          />
        </div>

        <div className="my-4 flex flex-col items-center justify-center">
          <AudioWaveform
            level={audioLevel}
            state={voiceState}
            isMuted={isMuted}
            isSaving={isSavingProposal}
          />
          <span className="mt-2 font-mono text-xs tabular-nums text-[#A1A1A1]">
            {formatTimer(elapsedSeconds)}
          </span>
        </div>

        <div className="space-y-2.5">
          {errorMessage ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-[#343434] bg-[#0D0D0D] p-3 text-xs leading-relaxed text-[#F5F5F5]"
            >
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#A1A1A1]" />
              <span>{errorMessage}</span>
            </div>
          ) : null}

          {warningMessage ? (
            <div className="rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#A1A1A1]">
              {warningMessage}
            </div>
          ) : null}

          {!isSessionActive ? (
            <div className="space-y-2">
              <button
                type="button"
                onClick={() => void startSession(mode, displayName)}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-4 py-2.5 text-sm font-semibold text-[#080808] transition-colors hover:bg-[#E2E2E2]"
              >
                <Mic className="h-4 w-4" />
                <span>Start conversation</span>
              </button>

              <button
                type="button"
                onClick={() => void startSession(mode, displayName, { textOnly: true })}
                className="w-full py-1.5 text-center text-xs text-[#A1A1A1] transition-colors hover:text-[#F5F5F5]"
              >
                Continue without microphone
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={toggleMute}
                className="flex items-center justify-center gap-2 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2.5 text-sm font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818]"
              >
                {isMuted ? (
                  <>
                    <MicOff className="h-4 w-4 text-[#A1A1A1]" />
                    <span>Unmute</span>
                  </>
                ) : (
                  <>
                    <Mic className="h-4 w-4" />
                    <span>Mute</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => void endSession()}
                className="flex items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-3 py-2.5 text-sm font-semibold text-[#080808] transition-colors hover:bg-[#E2E2E2]"
              >
                <PhoneOff className="h-4 w-4" />
                <span>End session</span>
              </button>
            </div>
          )}
        </div>
      </section>

      {/* Right Panel: Conversation & Handover */}
      <section
        aria-label="Conversation and handover actions"
        className="flex flex-col justify-between rounded-xl border border-[#242424] bg-[#111111] p-5 lg:col-span-7 lg:h-[calc(100vh-10.5rem)] lg:min-h-[480px] lg:max-h-[640px]"
      >
        {/* Top bar */}
        <div className="relative flex items-center justify-between gap-2 border-b border-[#242424] pb-3">
          <div className="flex items-center gap-1 rounded-lg border border-[#242424] bg-[#0D0D0D] p-1">
            <button
              type="button"
              onClick={() => setActiveTab("conversation")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === "conversation"
                  ? "bg-[#181818] text-[#F5F5F5]"
                  : "text-[#A1A1A1] hover:text-[#F5F5F5]"
              }`}
            >
              Conversation
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("handover")}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeTab === "handover"
                  ? "bg-[#181818] text-[#F5F5F5]"
                  : "text-[#A1A1A1] hover:text-[#F5F5F5]"
              }`}
            >
              <span>Handover</span>
              {pendingProposals.length > 0 ? (
                <span className="rounded bg-[#F5F5F5] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#080808]">
                  {pendingProposals.length}
                </span>
              ) : null}
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            <Link
              href="/tasks"
              className="rounded-md px-2 py-1 text-xs tabular-nums text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5]"
            >
              {healthError ? "Offline" : `${openTasks.length} open`}
            </Link>
            <button
              type="button"
              onClick={refreshOperationalState}
              disabled={refreshingOps}
              title="Refresh open tasks"
              aria-label="Refresh open tasks"
              className="rounded-md p-1.5 text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshingOps ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={() => setDiagnosticsOpen((prev) => !prev)}
              aria-expanded={diagnosticsOpen}
              aria-label="Session diagnostics"
              title="Session diagnostics"
              className={`rounded-md p-1.5 transition-colors ${
                diagnosticsOpen
                  ? "bg-[#181818] text-[#F5F5F5]"
                  : "text-[#666666] hover:bg-[#181818] hover:text-[#A1A1A1]"
              }`}
            >
              <Info className="h-3.5 w-3.5" />
            </button>
          </div>

          {diagnosticsOpen ? (
            <div className="absolute right-0 top-11 z-20 w-72 rounded-xl border border-[#242424] bg-[#0D0D0D] p-3.5 text-xs shadow-lg">
              <div className="flex items-center justify-between border-b border-[#242424] pb-2">
                <span className="font-medium text-[#F5F5F5]">Diagnostics</span>
                <button
                  type="button"
                  onClick={() => setDiagnosticsOpen(false)}
                  aria-label="Close diagnostics"
                  className="text-[#666666] hover:text-[#F5F5F5]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <dl className="mt-2.5 space-y-1.5 text-[11px]">
                <div className="flex justify-between gap-2">
                  <dt className="text-[#666666]">Backend</dt>
                  <dd className="text-[#F5F5F5]">
                    {healthError ? "Offline" : health ? "Connected" : "Checking"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[#666666]">Voice provider</dt>
                  <dd className="text-[#F5F5F5]">
                    {health?.voice_provider_configured ? "Ready" : "Key missing"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[#666666]">Model</dt>
                  <dd className="max-w-[160px] truncate font-mono text-[#A1A1A1]">
                    {activeModel || health?.voice_model || "—"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[#666666]">Session</dt>
                  <dd className="font-mono text-[#A1A1A1]">{session?.id || "Not started"}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-[#666666]">Timezone</dt>
                  <dd className="text-[#A1A1A1]">{displayTimezone}</dd>
                </div>
              </dl>
            </div>
          ) : null}
        </div>

        {/* Main body */}
        {activeTab === "conversation" ? (
          <div className="my-3 flex min-h-0 flex-1 flex-col overflow-y-auto pr-1">
            {transcript.length === 0 && orderedProposals.length === 0 ? (
              <div className="flex flex-1 flex-col items-center justify-center px-6 py-8 text-center">
                <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-[#242424] bg-[#0D0D0D]">
                  <Mic className="h-4 w-4 text-[#A1A1A1]" />
                </div>
                <p className="text-sm font-medium text-[#F5F5F5]">
                  {isSessionActive ? "Listening" : "Ready for shift handover"}
                </p>
                <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#A1A1A1]">
                  {mode === "outgoing"
                    ? "Speak in English, Hindi, or Hinglish about pending work or deadlines. Relay confirms before saving."
                    : "Ask what needs attention. Relay checks current tasks saved from previous shifts."}
                </p>
              </div>
            ) : (
              <div className="space-y-3 py-1">
                {transcript.map((entry) => (
                  <div
                    key={entry.id}
                    className={`rounded-xl px-4 py-3 ${
                      entry.speaker === "user"
                        ? "border border-[#242424] bg-[#161616]"
                        : "bg-[#0D0D0D]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-[#A1A1A1]">
                        {entry.speaker === "assistant" ? "Relay" : "You"}
                      </span>
                      <span className="font-mono text-[10px] tabular-nums text-[#666666]">
                        {!entry.isFinal
                          ? "live"
                          : formatShortTimeIST(entry.timestamp, displayTimezone)}
                      </span>
                    </div>
                    <p className="mt-1 text-sm leading-relaxed text-[#F5F5F5]">
                      {entry.text}
                    </p>
                  </div>
                ))}

                {orderedProposals.map((proposal) => (
                  <InlineConfirmationCard
                    key={proposal.proposal_id}
                    proposal={proposal}
                    displayTimezone={displayTimezone}
                    onConfirm={confirmProposal}
                    onCancel={cancelProposal}
                  />
                ))}

                <div ref={conversationEndRef} />
              </div>
            )}
          </div>
        ) : (
          <div className="my-3 min-h-0 flex-1 space-y-5 overflow-y-auto pr-1">
            <div className="space-y-2.5">
              <h3 className="text-xs font-medium text-[#A1A1A1]">Activity</h3>

              {proposals.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[#242424] bg-[#0D0D0D] p-4 text-xs leading-relaxed text-[#A1A1A1]">
                  No actions in this session yet. Proposed tasks, updates, and handovers
                  appear here as they happen.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {proposals.map((proposal) => {
                    const tasksList = getProposedTasksList(proposal);
                    return (
                      <div
                        key={proposal.proposal_id}
                        className="space-y-2.5 rounded-xl border border-[#242424] bg-[#0D0D0D] p-3.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium text-[#F5F5F5]">
                            {getActivityLabel(proposal)}
                          </span>
                          <ActivityStatusLabel proposal={proposal} />
                        </div>

                        {proposal.action_type === "create_tasks" && tasksList.length > 0 ? (
                          <div className="space-y-1.5">
                            {tasksList.map((task, idx) => (
                              <div
                                key={idx}
                                className="flex items-start justify-between gap-3 rounded-lg bg-[#111111] px-3 py-2"
                              >
                                <div className="min-w-0">
                                  <p className="font-medium text-[#F5F5F5]">
                                    {String(task.title || "")}
                                  </p>
                                  <p className="text-[11px] text-[#A1A1A1]">
                                    {String(task.location || "—")}
                                    {task.asset_identifier
                                      ? ` · ${String(task.asset_identifier)}`
                                      : ""}
                                    {task.due_at
                                      ? ` · Due ${formatDateTimeIST(String(task.due_at), displayTimezone)}`
                                      : ""}
                                  </p>
                                </div>
                                <span className="shrink-0 text-[11px] text-[#A1A1A1]">
                                  {String(task.priority || "Medium")}
                                </span>
                              </div>
                            ))}
                          </div>
                        ) : null}

                        {proposal.action_type === "update_task" ? (
                          <div className="rounded-lg bg-[#111111] px-3 py-2 text-[#A1A1A1]">
                            <p className="font-medium text-[#F5F5F5]">
                              {String(proposal.validated_payload?.task_title || "Existing task")}
                            </p>
                            {Array.isArray(proposal.validated_payload?.tasks)
                              ? (
                                  proposal.validated_payload.tasks as Array<Record<string, unknown>>
                                ).map((t, idx) => (
                                  <p key={idx} className="mt-0.5 text-[11px] text-[#A1A1A1]">
                                    {String(t.title || "")} ({String(t.location || "—")})
                                  </p>
                                ))
                              : null}
                            {formatReadableUpdates(
                              proposal.validated_payload?.updates as
                                | Record<string, unknown>
                                | undefined
                            ).map((line, i) => (
                              <p key={i} className="mt-0.5 text-[11px]">
                                {line}
                              </p>
                            ))}
                          </div>
                        ) : null}

                        {proposal.action_type === "generate_handover" ? (
                          <p className="rounded-lg bg-[#111111] px-3 py-2 text-[#F5F5F5]">
                            {String(proposal.validated_payload?.summary || "")}
                          </p>
                        ) : null}

                        {proposal.confirmation_status === "confirmed" ? (
                          <p className="text-[11px] text-[#A1A1A1]">
                            {getConfirmedHeadline(proposal)} successfully.
                          </p>
                        ) : null}

                        {proposal.confirmation_status === "pending" ? (
                          <div className="flex items-center gap-2 pt-0.5">
                            <button
                              type="button"
                              disabled={Boolean(proposal.executing)}
                              onClick={() => void confirmProposal(proposal.proposal_id)}
                              className="inline-flex items-center gap-1.5 rounded-lg bg-[#F5F5F5] px-3 py-1.5 text-xs font-semibold text-[#080808] transition-colors hover:bg-[#E2E2E2] disabled:opacity-50"
                            >
                              {proposal.executing ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Check className="h-3.5 w-3.5" />
                              )}
                              <span>{proposal.executing ? "Saving..." : "Confirm & save"}</span>
                            </button>
                            <button
                              type="button"
                              disabled={Boolean(proposal.executing)}
                              onClick={() => void cancelProposal(proposal.proposal_id)}
                              className="rounded-lg border border-[#242424] bg-[#111111] px-3 py-1.5 text-xs text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="space-y-2.5 border-t border-[#242424] pt-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-medium text-[#A1A1A1]">
                  Open tasks ({openTasks.length})
                </h3>
                <div className="flex items-center gap-3">
                  {latestHandover?.handover ? (
                    <Link
                      href="/handovers"
                      className="text-[11px] text-[#666666] transition-colors hover:text-[#A1A1A1]"
                    >
                      Latest handover
                    </Link>
                  ) : null}
                  <Link
                    href="/tasks"
                    className="inline-flex items-center gap-1 text-xs font-medium text-[#A1A1A1] transition-colors hover:text-[#F5F5F5]"
                  >
                    <span>All tasks</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
              </div>

              {openTasks.length === 0 ? (
                <p className="text-xs text-[#666666]">No open tasks.</p>
              ) : (
                <div className="divide-y divide-[#242424] rounded-xl border border-[#242424] bg-[#0D0D0D]">
                  {openTasks.slice(0, 6).map((task) => (
                    <div
                      key={task.id}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-[#F5F5F5]">{task.title}</p>
                        <p className="truncate text-[11px] text-[#A1A1A1]">
                          {task.location}
                          {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
                          {task.assigned_to ? ` · Assigned to ${task.assigned_to}` : ""}
                          {task.due_at
                            ? ` · Due ${formatDateTimeIST(task.due_at, displayTimezone)}`
                            : ""}
                        </p>
                      </div>
                      <span className="shrink-0 text-[11px] text-[#A1A1A1]">
                        {task.priority}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Anchored bottom text input */}
        <form onSubmit={handleSendText} className="border-t border-[#242424] pt-3">
          <div className="flex items-center gap-2">
            <input
              id="text-fallback-input"
              type="text"
              aria-label="Message input"
              value={textInput}
              disabled={!isSessionActive || voiceState === "connecting"}
              onChange={(e) => setTextInput(e.target.value)}
              placeholder={
                isSessionActive ? "Type a message..." : "Start a session to type a message..."
              }
              className="flex-1 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2 text-sm text-[#F5F5F5] placeholder-[#666666] outline-none transition-colors focus:border-[#F5F5F5] disabled:cursor-not-allowed disabled:opacity-55"
            />
            <button
              type="submit"
              disabled={!isSessionActive || voiceState === "connecting" || !textInput.trim()}
              aria-label="Send message"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[#242424] bg-[#0D0D0D] text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
