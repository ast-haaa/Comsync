"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ClipboardCheck,
  Loader2,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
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

function formatLocalTimestamp(isoString: string | null | undefined, tz: string): string {
  if (!isoString) return "No deadline";
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: tz,
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(isoString));
  } catch {
    return isoString;
  }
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

function proposalStatusLabel(proposal: PendingProposal): string {
  if (proposal.executing) return "Executing";
  if (proposal.confirmation_status === "pending") return "Awaiting confirmation";
  if (proposal.confirmation_status === "confirmed") return "Completed";
  if (proposal.confirmation_status === "cancelled") return "Cancelled";
  return "Failed";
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
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  const refreshOperationalState = useCallback(() => {
    void fetchTasks()
      .then((items) => setLiveTasks(items))
      .catch(() => {});
    void fetchLatestHandover()
      .then((data) => setLatestHandover(data))
      .catch(() => {});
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
    refreshOperationalState();
    return () => {
      active = false;
    };
  }, [refreshOperationalState]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [transcript]);

  function handleSendText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sendTextFallback(textInput)) {
      setTextInput("");
    }
  }

  const displayTimezone = health?.timezone || "Asia/Kolkata";
  const pendingProposals = proposals.filter((p) => p.confirmation_status === "pending");
  const openTasks = liveTasks.filter((t) => t.status !== "Resolved");
  const statusText =
    voiceState === "listening" && isMuted ? "Muted" : STATE_LABELS[voiceState];

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Left Panel: Voice Interface */}
      <section
        aria-label="Voice interface"
        className="flex flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-5"
      >
        <div className="space-y-4">
          <div className="flex items-center justify-between border-b border-[#242424] pb-3">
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

          <div className="space-y-2">
            <label className="block text-[11px] uppercase tracking-wider text-[#666666]">
              Shift Mode
            </label>
            <div className="grid grid-cols-2 gap-2 rounded-lg border border-[#242424] bg-[#0D0D0D] p-1">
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

        <div className="my-6 flex flex-col items-center justify-center">
          <AudioWaveform level={audioLevel} state={voiceState} isMuted={isMuted} />
          <div className="mt-3 flex items-center gap-3 font-mono text-xs text-[#A1A1A1]">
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

      {/* Right Panel: Conversation & Handover Proposals */}
      <section
        aria-label="Conversation and handover actions"
        className="flex min-h-[520px] flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-7"
      >
        <div className="space-y-3 border-b border-[#242424] pb-3">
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
                  <span className="rounded border border-[#242424] bg-[#F5F5F5] px-1.5 py-0.2 font-mono text-[10px] text-[#080808]">
                    {pendingProposals.length}
                  </span>
                ) : null}
              </button>
            </div>

            <div className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 font-mono text-[11px] text-[#A1A1A1]">
              {healthError
                ? "Backend unreachable"
                : health
                  ? health.voice_provider_configured
                    ? `SQLite ready · ${openTasks.length} open`
                    : `GEMINI_API_KEY missing · ${openTasks.length} open`
                  : "Checking backend..."}
            </div>
          </div>

          {/* Persistent inline confirmation banner when user is on Conversation tab */}
          {activeTab === "conversation" && pendingProposals.length > 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#242424] bg-[#0D0D0D] px-3.5 py-2.5">
              <div className="text-xs text-[#F5F5F5]">
                <span className="font-medium">Action awaiting confirmation:</span>{" "}
                <span className="text-[#A1A1A1]">
                  {pendingProposals[0].action_type.replace("_", " ")} (
                  {pendingProposals[0].proposal_id})
                </span>
              </div>
              <div className="flex items-center gap-2">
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
          <div className="my-4 flex-1 space-y-3 overflow-y-auto pr-1 max-h-[340px]">
            {transcript.length === 0 ? (
              <div className="flex h-full min-h-[240px] flex-col items-center justify-center rounded-lg border border-dashed border-[#242424] bg-[#0D0D0D] p-6 text-center">
                <p className="text-sm font-medium text-[#F5F5F5]">
                  {isSessionActive
                    ? `Session ${session?.id ?? ""} active`
                    : "No active conversation"}
                </p>
                <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#A1A1A1]">
                  {mode === "outgoing"
                    ? "Report pending lab issues, completed work, and deadlines. Relay will propose tasks and ask for confirmation before saving."
                    : "Ask Relay what requires attention. Relay retrieves saved tasks and handover context directly from SQLite."}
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
                    {!entry.isFinal ? (
                      <span className="font-mono text-[10px] text-[#666666]">live</span>
                    ) : null}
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
            {/* Proposed Actions */}
            <div className="space-y-2.5">
              <h3 className="text-[11px] uppercase tracking-wider text-[#666666]">
                Proposed &amp; Committed Actions
              </h3>

              {proposals.length === 0 ? (
                <div className="rounded-lg border border-dashed border-[#242424] bg-[#0D0D0D] p-4 text-xs text-[#A1A1A1]">
                  No proposals in this session yet. Proposed tasks, task updates, and
                  handovers appear here for review and confirmation.
                </div>
              ) : (
                proposals.map((proposal) => {
                  const statusLabel = proposalStatusLabel(proposal);
                  const tasksList = Array.isArray(proposal.validated_payload?.tasks)
                    ? (proposal.validated_payload.tasks as Array<Record<string, unknown>>)
                    : [];
                  const resultTaskIds = Array.isArray(proposal.result_payload?.task_ids)
                    ? (proposal.result_payload.task_ids as number[])
                    : [];

                  return (
                    <div
                      key={proposal.proposal_id}
                      className="space-y-3 rounded-lg border border-[#242424] bg-[#0D0D0D] p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs text-[#F5F5F5]">
                          {proposal.action_type} · {proposal.proposal_id}
                        </span>
                        <span className="rounded border border-[#242424] bg-[#111111] px-2 py-0.5 font-mono text-[11px] text-[#A1A1A1]">
                          {statusLabel}
                        </span>
                      </div>

                      {proposal.action_type === "create_tasks" && tasksList.length > 0 ? (
                        <div className="space-y-2">
                          {tasksList.map((task, idx) => (
                            <div
                              key={idx}
                              className="rounded-md border border-[#242424] bg-[#111111] p-3 text-xs"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium text-[#F5F5F5]">
                                  {resultTaskIds[idx] ? `#${resultTaskIds[idx]} · ` : ""}
                                  {String(task.title || "")}
                                </span>
                                <span className="font-mono text-[11px] text-[#A1A1A1]">
                                  {String(task.priority || "Medium")}
                                </span>
                              </div>
                              <p className="mt-1 text-[#A1A1A1]">
                                {String(task.location || "")}
                                {task.asset_identifier
                                  ? ` · ${String(task.asset_identifier)}`
                                  : ""}
                                {" · "}
                                {formatLocalTimestamp(
                                  task.due_at ? String(task.due_at) : null,
                                  displayTimezone
                                )}
                              </p>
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
                          <p className="mt-1 font-mono text-[11px]">
                            {JSON.stringify(proposal.validated_payload?.updates ?? {})}
                          </p>
                        </div>
                      ) : null}

                      {proposal.action_type === "generate_handover" ? (
                        <div className="rounded-md border border-[#242424] bg-[#111111] p-3 text-xs text-[#A1A1A1]">
                          <p className="text-[#F5F5F5]">
                            {String(proposal.validated_payload?.summary ?? "")}
                          </p>
                          {proposal.result_payload?.handover_id ? (
                            <p className="mt-1 font-mono text-[11px] text-[#F5F5F5]">
                              Handover #{String(proposal.result_payload.handover_id)} saved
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
                            className="inline-flex items-center gap-1.5 rounded-md bg-[#F5F5F5] px-3 py-1.5 text-xs font-medium text-[#080808] hover:opacity-90 disabled:opacity-50"
                          >
                            <Check className="h-3.5 w-3.5" />
                            <span>Confirm</span>
                          </button>
                          <button
                            type="button"
                            disabled={Boolean(proposal.executing)}
                            onClick={() => void cancelProposal(proposal.proposal_id)}
                            className="inline-flex items-center gap-1.5 rounded-md border border-[#242424] bg-[#111111] px-3 py-1.5 text-xs font-medium text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5] disabled:opacity-50"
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

            {/* Persistent SQLite Open Tasks Snapshot */}
            <div className="space-y-2 border-t border-[#242424] pt-3">
              <div className="flex items-center justify-between">
                <h3 className="text-[11px] uppercase tracking-wider text-[#666666]">
                  Persisted Open Tasks ({openTasks.length})
                </h3>
                {latestHandover?.handover ? (
                  <span className="font-mono text-[11px] text-[#666666]">
                    Last Handover #{latestHandover.handover.id}
                  </span>
                ) : null}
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
                          #{task.id} · {task.title}
                        </p>
                        <p className="truncate text-[#A1A1A1]">
                          {task.location}
                          {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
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

        {/* Accessibility / mic failure text fallback */}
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
