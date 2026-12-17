"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Loader2,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
  RefreshCw,
  Send,
  Volume2,
  X,
  XCircle,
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
  processing: "Processing",
  speaking: "Speaking",
  awaiting_confirmation: "Awaiting confirmation",
  action_completed: "Action completed",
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

function StateIcon({ state, isMuted }: { state: VoiceState; isMuted: boolean }) {
  if (state === "connecting" || state === "processing") {
    return <Loader2 className="h-3.5 w-3.5 animate-spin text-[#FFFFFF]" />;
  }
  if (state === "speaking") {
    return <Volume2 className="h-3.5 w-3.5 text-[#FFFFFF]" />;
  }
  if (state === "awaiting_confirmation") {
    return <ClipboardCheck className="h-3.5 w-3.5 text-[#FFFFFF]" />;
  }
  if (state === "action_completed") {
    return <CheckCircle2 className="h-3.5 w-3.5 text-[#FFFFFF]" />;
  }
  if (state === "listening") {
    return isMuted ? (
      <MicOff className="h-3.5 w-3.5 text-[#BDBDBD]" />
    ) : (
      <Radio className="h-3.5 w-3.5 text-[#FFFFFF]" />
    );
  }
  if (state === "error") {
    return <AlertCircle className="h-3.5 w-3.5 text-[#FFFFFF]" />;
  }
  return <Mic className="h-3.5 w-3.5 text-[#D4D4D4]" />;
}

function ProposalStatusBadge({ proposal }: { proposal: PendingProposal }) {
  if (proposal.executing) {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#3A3A3A] bg-[#181818] px-2 py-0.5 font-mono text-[11px] text-[#FFFFFF]">
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>Executing</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "pending") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#FFFFFF]/45 bg-[#181818] px-2 py-0.5 font-mono text-[11px] text-[#FFFFFF]">
        <Clock className="h-3 w-3" />
        <span>Awaiting confirmation</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "confirmed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#343434] bg-[#141414] px-2 py-0.5 font-mono text-[11px] text-[#FFFFFF]">
        <CheckCircle2 className="h-3 w-3" />
        <span>Completed</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "cancelled") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#2C2C2C] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#9A9A9A]">
        <XCircle className="h-3 w-3" />
        <span>Cancelled</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-[#343434] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#D4D4D4]">
      <AlertCircle className="h-3 w-3" />
      <span>Failed</span>
    </span>
  );
}

export function VoiceSessionConsole() {
  const [mode, setMode] = useState<ShiftMode>("outgoing");
  const [displayName, setDisplayName] = useState<string>("");
  const [textInput, setTextInput] = useState<string>("");
  const [activeTab, setActiveTab] = useState<"conversation" | "handover">("conversation");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [liveTasks, setLiveTasks] = useState<TaskRecord[]>([]);
  const [latestHandover, setLatestHandover] = useState<HandoverLatestPayload | null>(null);
  const [refreshingOps, setRefreshingOps] = useState<boolean>(false);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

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

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [transcript]);

  function handleSendText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sendTextFallback(textInput)) {
      setTextInput("");
    }
  }

  const displayTimezone = health?.timezone || DEFAULT_TIMEZONE;
  const pendingProposals = proposals.filter((p) => p.confirmation_status === "pending");
  const openTasks = liveTasks.filter((t) => t.status !== "Resolved");
  const statusText =
    voiceState === "listening" && isMuted ? "Muted" : STATE_LABELS[voiceState];

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Left Panel: Voice Interface */}
      <section
        aria-label="Voice interface"
        className="flex min-h-[560px] flex-col justify-between rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-6 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] lg:col-span-5"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2 border-b border-[#262626] pb-3.5">
            <div>
              <p className="text-sm font-semibold text-[#FFFFFF]">Relay</p>
              <p className="text-xs text-[#B5B5B5]">
                English, Hindi &amp; Hinglish voice agent
              </p>
            </div>
            <div className="flex items-center gap-2 rounded-md border border-[#343434] bg-[#0B0B0B] px-2.5 py-1">
              <StateIcon state={voiceState} isMuted={isMuted} />
              <span className="font-mono text-[11px] font-medium text-[#FFFFFF]">
                {statusText}
              </span>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <label className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                Shift Mode
              </label>
              <span className="text-[11px] text-[#B0B0B0]">
                {mode === "outgoing"
                  ? "Report issues & deadlines"
                  : "Review & update pending work"}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-[#2C2C2C] bg-[#0A0A0A] p-1">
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
                        ? "bg-[#FFFFFF] text-[#080808]"
                        : "text-[#D4D4D4] hover:bg-[#181818] hover:text-[#FFFFFF]"
                    }`}
                  >
                    {option}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="employee-name"
              className="block text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]"
            >
              Employee Name (Optional)
            </label>
            <input
              id="employee-name"
              type="text"
              value={displayName}
              disabled={isSessionActive}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="e.g. Lab Assistant"
              maxLength={80}
              className="w-full rounded-lg border border-[#2E2E2E] bg-[#0A0A0A] px-3 py-2 text-sm text-[#FFFFFF] placeholder-[#7C7C7C] outline-none transition-colors focus:border-[#FFFFFF] disabled:cursor-not-allowed disabled:opacity-60"
            />
          </div>
        </div>

        <div className="my-5 flex flex-col items-center justify-center">
          <AudioWaveform level={audioLevel} state={voiceState} isMuted={isMuted} />
          <div className="mt-3 flex items-center gap-2.5 font-mono text-xs tabular-nums text-[#D4D4D4]">
            <span>{formatTimer(elapsedSeconds)}</span>
            {activeModel ? (
              <>
                <span className="text-[#787878]">/</span>
                <span className="max-w-[200px] truncate text-[#A8A8A8]">
                  {activeModel}
                </span>
              </>
            ) : null}
          </div>
        </div>

        <div className="space-y-2.5">
          {errorMessage ? (
            <div
              role="alert"
              className="rounded-lg border border-[#3C3C3C] bg-[#0B0B0B] p-3 text-xs leading-relaxed text-[#FFFFFF]"
            >
              <div className="flex items-start gap-2">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#D4D4D4]" />
                <span>{errorMessage}</span>
              </div>
            </div>
          ) : null}

          {warningMessage ? (
            <div className="rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs text-[#D4D4D4]">
              {warningMessage}
            </div>
          ) : null}

          {!isSessionActive ? (
            <div className="space-y-2">
              <button
                type="button"
                onClick={() => void startSession(mode, displayName)}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#FFFFFF] px-4 py-2.5 text-sm font-semibold text-[#080808] transition-colors hover:bg-[#EAEAEA]"
              >
                <Mic className="h-4 w-4" />
                <span>Start conversation</span>
              </button>

              <button
                type="button"
                onClick={() =>
                  void startSession(mode, displayName, { textOnly: true })
                }
                className="w-full rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs font-medium text-[#D0D0D0] transition-colors hover:border-[#424242] hover:bg-[#171717] hover:text-[#FFFFFF]"
              >
                Start text fallback (without microphone)
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={toggleMute}
                className="flex items-center justify-center gap-2 rounded-lg border border-[#343434] bg-[#0B0B0B] px-3 py-2.5 text-sm font-medium text-[#FFFFFF] transition-colors hover:bg-[#181818]"
              >
                {isMuted ? (
                  <>
                    <MicOff className="h-4 w-4 text-[#C8C8C8]" />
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
                className="flex items-center justify-center gap-2 rounded-lg bg-[#FFFFFF] px-3 py-2.5 text-sm font-semibold text-[#080808] transition-colors hover:bg-[#EAEAEA]"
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
        className="flex min-h-[560px] flex-col justify-between rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-6 shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] lg:col-span-7"
      >
        <div className="space-y-3 border-b border-[#262626] pb-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-[#2C2C2C] bg-[#0A0A0A] p-1">
              <button
                type="button"
                onClick={() => setActiveTab("conversation")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "conversation"
                    ? "bg-[#1D1D1D] text-[#FFFFFF]"
                    : "text-[#BDBDBD] hover:text-[#FFFFFF]"
                }`}
              >
                Conversation
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("handover")}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "handover"
                    ? "bg-[#1D1D1D] text-[#FFFFFF]"
                    : "text-[#BDBDBD] hover:text-[#FFFFFF]"
                }`}
              >
                <span>Handover</span>
                {pendingProposals.length > 0 ? (
                  <span className="rounded bg-[#FFFFFF] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#080808]">
                    {pendingProposals.length}
                  </span>
                ) : null}
              </button>
            </div>

            <div className="flex items-center gap-2">
              <div className="inline-flex items-center gap-2 rounded-md border border-[#2E2E2E] bg-[#0B0B0B] px-2.5 py-1 font-mono text-[11px] tabular-nums text-[#E5E5E5]">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    healthError ? "bg-[#666666]" : health ? "bg-[#FFFFFF]" : "bg-[#9A9A9A]"
                  }`}
                />
                <span>
                  {healthError
                    ? "Backend offline"
                    : health
                      ? health.voice_provider_configured
                        ? `API connected · Gemini ready · ${openTasks.length} open`
                        : `API connected · Key missing · ${openTasks.length} open`
                      : "Connecting API..."}
                </span>
              </div>
              <button
                type="button"
                onClick={refreshOperationalState}
                disabled={refreshingOps}
                title="Refresh backend and task status"
                aria-label="Refresh backend and task status"
                className="rounded-md border border-[#2E2E2E] bg-[#0B0B0B] p-1.5 text-[#D4D4D4] transition-colors hover:border-[#424242] hover:bg-[#181818] hover:text-[#FFFFFF] disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshingOps ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>

          {activeTab === "conversation" && pendingProposals.length > 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#FFFFFF]/35 bg-[#0B0B0B] px-3.5 py-2.5">
              <div className="text-xs text-[#FFFFFF]">
                <span className="font-semibold">Confirmation requested:</span>{" "}
                <span className="font-mono text-[#D4D4D4]">
                  {pendingProposals[0].action_type.replace("_", " ")} (
                  {pendingProposals[0].proposal_id})
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab("handover")}
                  className="rounded-md border border-[#343434] bg-[#141414] px-2.5 py-1 text-xs text-[#D4D4D4] hover:bg-[#1D1D1D] hover:text-[#FFFFFF]"
                >
                  Review
                </button>
                <button
                  type="button"
                  disabled={Boolean(pendingProposals[0].executing)}
                  onClick={() => void confirmProposal(pendingProposals[0].proposal_id)}
                  className="inline-flex items-center gap-1 rounded-md bg-[#FFFFFF] px-2.5 py-1 text-xs font-semibold text-[#080808] hover:bg-[#EAEAEA] disabled:opacity-50"
                >
                  <Check className="h-3 w-3" />
                  <span>Confirm</span>
                </button>
                <button
                  type="button"
                  disabled={Boolean(pendingProposals[0].executing)}
                  onClick={() => void cancelProposal(pendingProposals[0].proposal_id)}
                  className="inline-flex items-center gap-1 rounded-md border border-[#343434] bg-[#141414] px-2.5 py-1 text-xs font-medium text-[#D4D4D4] hover:bg-[#1D1D1D] hover:text-[#FFFFFF] disabled:opacity-50"
                >
                  <X className="h-3 w-3" />
                  <span>Cancel</span>
                </button>
              </div>
            </div>
          ) : null}
        </div>

        {activeTab === "conversation" ? (
          <div className="my-4 flex flex-1 flex-col">
            {transcript.length === 0 ? (
              <div className="flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed border-[#2E2E2E] bg-[#0B0B0B] p-8 text-center">
                <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-[#2E2E2E] bg-[#121212]">
                  <Mic className="h-4 w-4 text-[#FFFFFF]" />
                </div>
                <p className="text-sm font-medium text-[#FFFFFF]">
                  {isSessionActive
                    ? `Session ${session?.id ?? ""} active`
                    : "Ready for shift handover"}
                </p>
                <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#C0C0C0]">
                  {mode === "outgoing"
                    ? "Speak naturally in English, Hindi, or Hinglish to report pending issues and deadlines. Relay confirms details before saving."
                    : "Ask Relay what needs immediate attention. Relay retrieves committed tasks directly from SQLite."}
                </p>
              </div>
            ) : (
              <div className="max-h-[360px] flex-1 space-y-2.5 overflow-y-auto pr-1">
                {transcript.map((entry) => (
                  <div
                    key={entry.id}
                    className={`rounded-lg border border-[#2B2B2B] px-4 py-3 ${
                      entry.speaker === "assistant" ? "bg-[#0B0B0B]" : "bg-[#181818]"
                    }`}
                  >
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-semibold uppercase tracking-wider text-[#D4D4D4]">
                        {entry.speaker === "assistant" ? "Relay" : "You"}
                      </span>
                      <span className="font-mono text-[10px] tabular-nums text-[#949494]">
                        {!entry.isFinal
                          ? "live"
                          : formatShortTimeIST(entry.timestamp, displayTimezone)}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm leading-relaxed text-[#FFFFFF]">
                      {entry.text}
                    </p>
                  </div>
                ))}
                <div ref={transcriptEndRef} />
              </div>
            )}
          </div>
        ) : (
          <div className="my-4 max-h-[360px] flex-1 space-y-4 overflow-y-auto pr-1">
            <div className="space-y-2.5">
              <h3 className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                Proposed &amp; Executed Actions
              </h3>

              {proposals.length === 0 ? (
                <div className="rounded-lg border border-dashed border-[#2E2E2E] bg-[#0B0B0B] p-4 text-xs leading-relaxed text-[#C4C4C4]">
                  No proposals in this session yet. When Relay prepares tasks, task
                  updates, or a handover snapshot, they appear here for review and
                  confirmation.
                </div>
              ) : (
                proposals.map((proposal) => {
                  const tasksList = Array.isArray(proposal.validated_payload?.tasks)
                    ? (proposal.validated_payload.tasks as Array<Record<string, unknown>>)
                    : [];
                  const resultTaskIds = Array.isArray(proposal.result_payload?.task_ids)
                    ? (proposal.result_payload.task_ids as number[])
                    : [];
                  const updatedTaskObj = proposal.result_payload?.task as
                    | Record<string, unknown>
                    | undefined;

                  return (
                    <div
                      key={proposal.proposal_id}
                      className="space-y-3 rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-medium text-[#FFFFFF]">
                          {proposal.action_type} · {proposal.proposal_id}
                        </span>
                        <ProposalStatusBadge proposal={proposal} />
                      </div>

                      {proposal.action_type === "create_tasks" && tasksList.length > 0 ? (
                        <div className="space-y-2">
                          {tasksList.map((task, idx) => (
                            <div
                              key={idx}
                              className="rounded-md border border-[#2A2A2A] bg-[#121212] p-3 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-medium text-[#FFFFFF]">
                                  {resultTaskIds[idx] ? (
                                    <span className="mr-1.5 font-mono text-[#D4D4D4]">
                                      #{resultTaskIds[idx]}
                                    </span>
                                  ) : null}
                                  {String(task.title || "")}
                                </span>
                                <span className="rounded border border-[#343434] bg-[#0B0B0B] px-2 py-0.5 font-mono text-[10px] text-[#E0E0E0]">
                                  {String(task.priority || "Medium")}
                                </span>
                              </div>
                              <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-[#C8C8C8]">
                                <span>Location: {String(task.location || "—")}</span>
                                {task.asset_identifier ? (
                                  <span>Asset: {String(task.asset_identifier)}</span>
                                ) : null}
                                <span>
                                  Deadline:{" "}
                                  {task.due_at
                                    ? formatDateTimeIST(String(task.due_at), displayTimezone)
                                    : "None"}
                                </span>
                              </div>
                              {task.priority_reason ? (
                                <p className="mt-1 text-[11px] text-[#9A9A9A]">
                                  Reason: {String(task.priority_reason)}
                                </p>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      ) : null}

                      {proposal.action_type === "update_task" ? (
                        <div className="rounded-md border border-[#2A2A2A] bg-[#121212] p-3 text-xs text-[#C8C8C8]">
                          <p className="font-medium text-[#FFFFFF]">
                            Task #{String(proposal.validated_payload?.task_id ?? "")} ·{" "}
                            {String(proposal.validated_payload?.task_title ?? "")}
                          </p>
                          <p className="mt-1">
                            {String(proposal.validated_payload?.location ?? "")}
                            {proposal.validated_payload?.asset_identifier
                              ? ` · ${String(proposal.validated_payload.asset_identifier)}`
                              : ""}
                          </p>
                          <p className="mt-1.5 font-mono text-[11px] text-[#D4D4D4]">
                            Changes: {JSON.stringify(proposal.validated_payload?.updates ?? {})}
                          </p>
                          {updatedTaskObj?.status ? (
                            <p className="mt-1 font-mono text-[11px] text-[#FFFFFF]">
                              Committed status: {String(updatedTaskObj.status)}
                            </p>
                          ) : null}
                        </div>
                      ) : null}

                      {proposal.action_type === "generate_handover" ? (
                        <div className="rounded-md border border-[#2A2A2A] bg-[#121212] p-3 text-xs text-[#D4D4D4]">
                          <p className="text-[#FFFFFF]">
                            {String(proposal.validated_payload?.summary ?? "")}
                          </p>
                          {proposal.result_payload?.handover_id ? (
                            <p className="mt-1.5 font-mono text-[11px] text-[#FFFFFF]">
                              Saved as Handover #{String(proposal.result_payload.handover_id)}
                            </p>
                          ) : null}
                        </div>
                      ) : null}

                      {proposal.decision_message ? (
                        <p
                          className={`rounded-md border px-2.5 py-1.5 text-xs ${
                            proposal.confirmation_status === "failed"
                              ? "border-[#3D3D3D] bg-[#141414] text-[#FFFFFF]"
                              : "border-transparent bg-transparent px-0 py-0 text-[#D0D0D0]"
                          }`}
                        >
                          {proposal.decision_message}
                        </p>
                      ) : null}

                      {proposal.confirmation_status === "pending" ? (
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            type="button"
                            disabled={Boolean(proposal.executing)}
                            onClick={() => void confirmProposal(proposal.proposal_id)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-[#FFFFFF] px-3 py-1.5 text-xs font-semibold text-[#080808] transition-colors hover:bg-[#EAEAEA] disabled:opacity-50"
                          >
                            {proposal.executing ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Check className="h-3.5 w-3.5" />
                            )}
                            <span>{proposal.executing ? "Confirming..." : "Confirm"}</span>
                          </button>
                          <button
                            type="button"
                            disabled={Boolean(proposal.executing)}
                            onClick={() => void cancelProposal(proposal.proposal_id)}
                            className="inline-flex items-center gap-1.5 rounded-md border border-[#343434] bg-[#141414] px-3 py-1.5 text-xs font-medium text-[#D4D4D4] transition-colors hover:bg-[#1D1D1D] hover:text-[#FFFFFF] disabled:opacity-50"
                          >
                            <X className="h-3.5 w-3.5" />
                            <span>Cancel</span>
                          </button>
                        </div>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>

            <div className="space-y-2 border-t border-[#262626] pt-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]">
                  Persisted Open Tasks ({openTasks.length})
                </h3>
                <div className="flex items-center gap-3">
                  {latestHandover?.handover ? (
                    <span className="font-mono text-[11px] text-[#A8A8A8]">
                      Last Handover #{latestHandover.handover.id}
                    </span>
                  ) : null}
                  <Link
                    href="/tasks"
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#D4D4D4] hover:text-[#FFFFFF]"
                  >
                    <span>All tasks</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
              </div>

              {openTasks.length === 0 ? (
                <p className="text-xs text-[#9A9A9A]">
                  No open tasks stored in SQLite.
                </p>
              ) : (
                <div className="divide-y divide-[#262626] rounded-lg border border-[#2C2C2C] bg-[#0B0B0B]">
                  {openTasks.slice(0, 6).map((task) => (
                    <div
                      key={task.id}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-[#FFFFFF]">
                          <span className="mr-1.5 font-mono text-[#BDBDBD]">
                            #{task.id}
                          </span>
                          {task.title}
                        </p>
                        <p className="truncate text-[#BDBDBD]">
                          {task.location}
                          {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
                          {task.due_at
                            ? ` · Due ${formatDateTimeIST(task.due_at, displayTimezone)}`
                            : ""}
                        </p>
                      </div>
                      <span className="shrink-0 font-mono text-[11px] text-[#D4D4D4]">
                        {task.priority} · {task.status}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        <div className="border-t border-[#262626] pt-4">
          <form onSubmit={handleSendText} className="space-y-2">
            <label
              htmlFor="text-fallback-input"
              className="block text-[11px] font-medium uppercase tracking-wider text-[#9E9E9E]"
            >
              Text Fallback (Accessibility / Mic Unavailable)
            </label>
            <div className="flex gap-2">
              <input
                id="text-fallback-input"
                type="text"
                value={textInput}
                disabled={!isSessionActive || voiceState === "connecting"}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder={
                  isSessionActive
                    ? "Type a message to Relay..."
                    : "Start a session to send a text fallback message"
                }
                className="flex-1 rounded-lg border border-[#2E2E2E] bg-[#0A0A0A] px-3 py-2 text-sm text-[#FFFFFF] placeholder-[#828282] outline-none transition-colors focus:border-[#FFFFFF] disabled:cursor-not-allowed disabled:opacity-55"
              />
              <button
                type="submit"
                disabled={
                  !isSessionActive ||
                  voiceState === "connecting" ||
                  !textInput.trim()
                }
                aria-label="Send text fallback message"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#343434] bg-[#0D0D0D] px-3.5 py-2 text-xs font-medium text-[#FFFFFF] transition-colors hover:bg-[#1A1A1A] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Send className="h-3.5 w-3.5" />
                <span>Send</span>
              </button>
            </div>
          </form>
        </div>
      </section>
    </div>
  );
}
