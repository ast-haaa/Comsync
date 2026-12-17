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

function ProposalStatusBadge({ proposal }: { proposal: PendingProposal }) {
  if (proposal.executing) {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#242424] bg-[#181818] px-2 py-0.5 font-mono text-[11px] text-[#F5F5F5]">
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>Executing</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "pending") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#F5F5F5]/40 bg-[#181818] px-2 py-0.5 font-mono text-[11px] text-[#F5F5F5]">
        <Clock className="h-3 w-3" />
        <span>Awaiting confirmation</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "confirmed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#242424] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#F5F5F5]">
        <CheckCircle2 className="h-3 w-3" />
        <span>Completed</span>
      </span>
    );
  }
  if (proposal.confirmation_status === "cancelled") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-[#242424] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#666666]">
        <XCircle className="h-3 w-3" />
        <span>Cancelled</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-[#242424] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#A1A1A1]">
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
    Promise.allSettled([fetchTasks(), fetchLatestHandover()])
      .then(([tasksRes, handoverRes]) => {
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
    fetchBackendHealth()
      .then((data) => {
        if (!active) return;
        setHealth(data);
        setHealthError(null);
      })
      .catch((err) => {
        if (!active) return;
        setHealthError(err instanceof Error ? err.message : "Backend unavailable");
      });

    Promise.allSettled([fetchTasks(), fetchLatestHandover()]).then(
      ([tasksRes, handoverRes]) => {
        if (!active) return;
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
        className="flex min-h-[540px] flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-5"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2 border-b border-[#242424] pb-3.5">
            <div>
              <p className="text-sm font-medium text-[#F5F5F5]">Relay</p>
              <p className="text-xs text-[#666666]">
                English, Hindi &amp; Hinglish voice agent
              </p>
            </div>
            <div className="flex items-center gap-2 rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1">
              <StateIcon state={voiceState} isMuted={isMuted} />
              <span className="font-mono text-[11px] text-[#F5F5F5]">
                {statusText}
              </span>
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label className="text-[11px] uppercase tracking-wider text-[#666666]">
                Shift Mode
              </label>
              <span className="text-[11px] text-[#666666]">
                {mode === "outgoing"
                  ? "Report issues & deadlines"
                  : "Review & update pending work"}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-[#242424] bg-[#0D0D0D] p-1">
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
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="employee-name"
              className="block text-[11px] uppercase tracking-wider text-[#666666]"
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
              className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-sm text-[#F5F5F5] placeholder-[#666666] outline-none transition-colors focus:border-[#A1A1A1] disabled:cursor-not-allowed disabled:opacity-60"
            />
          </div>
        </div>

        <div className="my-5 flex flex-col items-center justify-center">
          <AudioWaveform level={audioLevel} state={voiceState} isMuted={isMuted} />
          <div className="mt-3 flex items-center gap-2.5 font-mono text-xs tabular-nums text-[#A1A1A1]">
            <span>{formatTimer(elapsedSeconds)}</span>
            {activeModel ? (
              <>
                <span className="text-[#666666]">/</span>
                <span className="max-w-[200px] truncate text-[#666666]">
                  {activeModel}
                </span>
              </>
            ) : null}
          </div>
        </div>

        <div className="space-y-3">
          {errorMessage ? (
            <div
              role="alert"
              className="rounded-lg border border-[#242424] bg-[#0D0D0D] p-3 text-xs leading-relaxed text-[#F5F5F5]"
            >
              <div className="flex items-start gap-2">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#A1A1A1]" />
                <span>{errorMessage}</span>
              </div>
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
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-4 py-2.5 text-sm font-medium text-[#080808] transition-opacity hover:opacity-90"
              >
                <Mic className="h-4 w-4" />
                <span>Start conversation</span>
              </button>

              <button
                type="button"
                onClick={() =>
                  void startSession(mode, displayName, { textOnly: true })
                }
                className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs font-medium text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5]"
              >
                Start text fallback (without microphone)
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
                className="flex items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-3 py-2.5 text-sm font-medium text-[#080808] transition-opacity hover:opacity-90"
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
        className="flex min-h-[540px] flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-7"
      >
        <div className="space-y-3 border-b border-[#242424] pb-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1 rounded-lg border border-[#242424] bg-[#0D0D0D] p-1">
              <button
                type="button"
                onClick={() => setActiveTab("conversation")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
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
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeTab === "handover"
                    ? "bg-[#181818] text-[#F5F5F5]"
                    : "text-[#A1A1A1] hover:text-[#F5F5F5]"
                }`}
              >
                <span>Handover</span>
                {pendingProposals.length > 0 ? (
                  <span className="rounded bg-[#F5F5F5] px-1.5 py-0.5 font-mono text-[10px] text-[#080808]">
                    {pendingProposals.length}
                  </span>
                ) : null}
              </button>
            </div>

            <div className="flex items-center gap-2">
              <span className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 font-mono text-[11px] tabular-nums text-[#A1A1A1]">
                {healthError
                  ? "Backend offline"
                  : health
                    ? health.voice_provider_configured
                      ? `Ready · ${openTasks.length} open`
                      : `API key missing · ${openTasks.length} open`
                    : "Checking..."}
              </span>
              <button
                type="button"
                onClick={refreshOperationalState}
                disabled={refreshingOps}
                title="Refresh tasks and handover state"
                aria-label="Refresh tasks and handover state"
                className="rounded-md border border-[#242424] bg-[#0D0D0D] p-1.5 text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshingOps ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>

          {activeTab === "conversation" && pendingProposals.length > 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#F5F5F5]/30 bg-[#0D0D0D] px-3.5 py-2.5">
              <div className="text-xs text-[#F5F5F5]">
                <span className="font-medium">Confirmation requested:</span>{" "}
                <span className="font-mono text-[#A1A1A1]">
                  {pendingProposals[0].action_type.replace("_", " ")} (
                  {pendingProposals[0].proposal_id})
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveTab("handover")}
                  className="rounded-md border border-[#242424] bg-[#111111] px-2.5 py-1 text-xs text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5]"
                >
                  Review
                </button>
                <button
                  type="button"
                  disabled={Boolean(pendingProposals[0].executing)}
                  onClick={() => void confirmProposal(pendingProposals[0].proposal_id)}
                  className="inline-flex items-center gap-1 rounded-md bg-[#F5F5F5] px-2.5 py-1 text-xs font-medium text-[#080808] hover:opacity-90 disabled:opacity-50"
                >
                  <Check className="h-3 w-3" />
                  <span>Confirm</span>
                </button>
                <button
                  type="button"
                  disabled={Boolean(pendingProposals[0].executing)}
                  onClick={() => void cancelProposal(pendingProposals[0].proposal_id)}
                  className="inline-flex items-center gap-1 rounded-md border border-[#242424] bg-[#111111] px-2.5 py-1 text-xs font-medium text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
                >
                  <X className="h-3 w-3" />
                  <span>Cancel</span>
                </button>
              </div>
            </div>
          ) : null}
        </div>

        {activeTab === "conversation" ? (
          <div className="my-4 flex-1 space-y-2.5 overflow-y-auto pr-1 max-h-[340px]">
            {transcript.length === 0 ? (
              <div className="flex h-full min-h-[260px] flex-col items-center justify-center rounded-lg border border-dashed border-[#242424] bg-[#0D0D0D] p-6 text-center">
                <p className="text-sm font-medium text-[#F5F5F5]">
                  {isSessionActive
                    ? `Session ${session?.id ?? ""} active`
                    : "Ready for shift handover"}
                </p>
                <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#A1A1A1]">
                  {mode === "outgoing"
                    ? "Speak naturally in English, Hindi, or Hinglish to report pending issues and deadlines. Relay confirms details before saving."
                    : "Ask Relay what needs immediate attention. Relay retrieves committed tasks directly from SQLite."}
                </p>
              </div>
            ) : (
              transcript.map((entry) => (
                <div
                  key={entry.id}
                  className={`rounded-lg border border-[#242424] px-4 py-3 ${
                    entry.speaker === "assistant" ? "bg-[#0D0D0D]" : "bg-[#181818]"
                  }`}
                >
                  <div className="flex items-center justify-between text-[11px] text-[#666666]">
                    <span className="font-medium uppercase tracking-wider text-[#A1A1A1]">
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
              ))
            )}
            <div ref={transcriptEndRef} />
          </div>
        ) : (
          <div className="my-4 flex-1 space-y-4 overflow-y-auto pr-1 max-h-[340px]">
            <div className="space-y-2.5">
              <h3 className="text-[11px] uppercase tracking-wider text-[#666666]">
                Proposed &amp; Executed Actions
              </h3>

              {proposals.length === 0 ? (
                <div className="rounded-lg border border-dashed border-[#242424] bg-[#0D0D0D] p-4 text-xs text-[#A1A1A1]">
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
                      className="space-y-3 rounded-lg border border-[#242424] bg-[#0D0D0D] p-4 transition-colors"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs text-[#F5F5F5]">
                          {proposal.action_type} · {proposal.proposal_id}
                        </span>
                        <ProposalStatusBadge proposal={proposal} />
                      </div>

                      {proposal.action_type === "create_tasks" && tasksList.length > 0 ? (
                        <div className="space-y-2">
                          {tasksList.map((task, idx) => (
                            <div
                              key={idx}
                              className="rounded-md border border-[#242424] bg-[#111111] p-3 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-medium text-[#F5F5F5]">
                                  {resultTaskIds[idx] ? (
                                    <span className="mr-1.5 font-mono text-[#A1A1A1]">
                                      #{resultTaskIds[idx]}
                                    </span>
                                  ) : null}
                                  {String(task.title || "")}
                                </span>
                                <span className="rounded border border-[#242424] bg-[#0D0D0D] px-2 py-0.5 font-mono text-[10px] text-[#A1A1A1]">
                                  {String(task.priority || "Medium")}
                                </span>
                              </div>
                              <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-[#A1A1A1]">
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
                                <p className="mt-1 text-[11px] text-[#666666]">
                                  Reason: {String(task.priority_reason)}
                                </p>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      ) : null}

                      {proposal.action_type === "update_task" ? (
                        <div className="rounded-md border border-[#242424] bg-[#111111] p-3 text-xs text-[#A1A1A1]">
                          <p className="font-medium text-[#F5F5F5]">
                            Task #{String(proposal.validated_payload?.task_id ?? "")} ·{" "}
                            {String(proposal.validated_payload?.task_title ?? "")}
                          </p>
                          <p className="mt-1">
                            {String(proposal.validated_payload?.location ?? "")}
                            {proposal.validated_payload?.asset_identifier
                              ? ` · ${String(proposal.validated_payload.asset_identifier)}`
                              : ""}
                          </p>
                          <p className="mt-1.5 font-mono text-[11px] text-[#A1A1A1]">
                            Changes: {JSON.stringify(proposal.validated_payload?.updates ?? {})}
                          </p>
                          {updatedTaskObj?.status ? (
                            <p className="mt-1 font-mono text-[11px] text-[#F5F5F5]">
                              Committed status: {String(updatedTaskObj.status)}
                            </p>
                          ) : null}
                        </div>
                      ) : null}

                      {proposal.action_type === "generate_handover" ? (
                        <div className="rounded-md border border-[#242424] bg-[#111111] p-3 text-xs text-[#A1A1A1]">
                          <p className="text-[#F5F5F5]">
                            {String(proposal.validated_payload?.summary ?? "")}
                          </p>
                          {proposal.result_payload?.handover_id ? (
                            <p className="mt-1.5 font-mono text-[11px] text-[#F5F5F5]">
                              Saved as Handover #{String(proposal.result_payload.handover_id)}
                            </p>
                          ) : null}
                        </div>
                      ) : null}

                      {proposal.decision_message ? (
                        <p className="text-xs text-[#A1A1A1]">
                          {proposal.decision_message}
                        </p>
                      ) : null}

                      {proposal.confirmation_status === "pending" ? (
                        <div className="flex items-center gap-2 pt-1">
                          <button
                            type="button"
                            disabled={Boolean(proposal.executing)}
                            onClick={() => void confirmProposal(proposal.proposal_id)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-[#F5F5F5] px-3 py-1.5 text-xs font-medium text-[#080808] transition-opacity hover:opacity-90 disabled:opacity-50"
                          >
                            <Check className="h-3.5 w-3.5" />
                            <span>Confirm</span>
                          </button>
                          <button
                            type="button"
                            disabled={Boolean(proposal.executing)}
                            onClick={() => void cancelProposal(proposal.proposal_id)}
                            className="inline-flex items-center gap-1.5 rounded-md border border-[#242424] bg-[#111111] px-3 py-1.5 text-xs font-medium text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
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

            <div className="space-y-2 border-t border-[#242424] pt-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[11px] uppercase tracking-wider text-[#666666]">
                  Persisted Open Tasks ({openTasks.length})
                </h3>
                <div className="flex items-center gap-3">
                  {latestHandover?.handover ? (
                    <span className="font-mono text-[11px] text-[#666666]">
                      Last Handover #{latestHandover.handover.id}
                    </span>
                  ) : null}
                  <Link
                    href="/tasks"
                    className="inline-flex items-center gap-1 text-[11px] text-[#A1A1A1] hover:text-[#F5F5F5]"
                  >
                    <span>All tasks</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
              </div>

              {openTasks.length === 0 ? (
                <p className="text-xs text-[#666666]">
                  No open tasks stored in SQLite.
                </p>
              ) : (
                <div className="divide-y divide-[#242424] rounded-lg border border-[#242424] bg-[#0D0D0D]">
                  {openTasks.slice(0, 6).map((task) => (
                    <div
                      key={task.id}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-[#F5F5F5]">
                          <span className="mr-1.5 font-mono text-[#A1A1A1]">
                            #{task.id}
                          </span>
                          {task.title}
                        </p>
                        <p className="truncate text-[#A1A1A1]">
                          {task.location}
                          {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
                          {task.due_at
                            ? ` · Due ${formatDateTimeIST(task.due_at, displayTimezone)}`
                            : ""}
                        </p>
                      </div>
                      <span className="shrink-0 font-mono text-[11px] text-[#A1A1A1]">
                        {task.priority} · {task.status}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        <div className="border-t border-[#242424] pt-4">
          <form onSubmit={handleSendText} className="space-y-2">
            <label
              htmlFor="text-fallback-input"
              className="block text-[11px] uppercase tracking-wider text-[#666666]"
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
                className="flex-1 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-sm text-[#F5F5F5] placeholder-[#666666] outline-none transition-colors focus:border-[#A1A1A1] disabled:cursor-not-allowed disabled:opacity-50"
              />
              <button
                type="submit"
                disabled={
                  !isSessionActive ||
                  voiceState === "connecting" ||
                  !textInput.trim()
                }
                aria-label="Send text fallback message"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2 text-xs font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:cursor-not-allowed disabled:opacity-40"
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
