"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Loader2,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
  Send,
  Volume2,
} from "lucide-react";

import { AudioWaveform } from "@/components/voice/AudioWaveform";
import { useVoiceSession } from "@/hooks/useVoiceSession";
import { fetchBackendHealth, type HealthResponse } from "@/lib/api";
import type { ShiftMode, VoiceState } from "@/types/voice";

const STATE_LABELS: Record<VoiceState, string> = {
  ready: "Ready",
  connecting: "Connecting",
  listening: "Listening",
  processing: "Processing",
  speaking: "Speaking",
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

export function VoiceSessionConsole() {
  const [mode, setMode] = useState<ShiftMode>("outgoing");
  const [displayName, setDisplayName] = useState<string>("");
  const [textInput, setTextInput] = useState<string>("");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  const {
    voiceState,
    session,
    isMuted,
    audioLevel,
    elapsedSeconds,
    transcript,
    errorMessage,
    warningMessage,
    activeModel,
    isSessionActive,
    startSession,
    toggleMute,
    sendTextFallback,
    endSession,
  } = useVoiceSession();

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

          {/* Shift mode selector */}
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

          {/* Optional display name */}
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

        {/* Central audio-reactive waveform */}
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

        {/* Errors / warnings */}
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

          {/* Controls */}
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

      {/* Right Panel: Conversation Transcript & Accessibility Fallback */}
      <section
        aria-label="Conversation transcript"
        className="flex min-h-[480px] flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-7"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#242424] pb-3">
          <div>
            <h2 className="text-sm font-medium text-[#F5F5F5]">Conversation</h2>
            <p className="mt-0.5 text-xs text-[#666666]">
              {session
                ? `Session ${session.id} · ${session.mode} shift`
                : "Speak naturally in English, Hindi, or Hinglish once connected."}
            </p>
          </div>

          <div className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 font-mono text-[11px] text-[#A1A1A1]">
            {healthError
              ? "Backend unreachable"
              : health
                ? health.voice_provider_configured
                  ? "Gemini Live key set"
                  : "GEMINI_API_KEY missing"
                : "Checking backend..."}
          </div>
        </div>

        {/* Transcript stream */}
        <div className="my-4 flex-1 space-y-3 overflow-y-auto pr-1 max-h-[340px]">
          {transcript.length === 0 ? (
            <div className="flex h-full min-h-[240px] flex-col items-center justify-center rounded-lg border border-dashed border-[#242424] bg-[#0D0D0D] p-6 text-center">
              <p className="text-sm font-medium text-[#F5F5F5]">
                {isSessionActive
                  ? "Listening for speech"
                  : "No active conversation"}
              </p>
              <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#A1A1A1]">
                {isSessionActive
                  ? "Start speaking to Relay—for example, report a computer lab issue or ask about handover details."
                  : "Click Start conversation, grant microphone permission, and speak naturally. Phase 3 will attach persistent task tools."}
              </p>
            </div>
          ) : (
            transcript.map((entry) => (
              <div
                key={entry.id}
                className={`rounded-lg border border-[#242424] px-4 py-3 ${
                  entry.speaker === "assistant"
                    ? "bg-[#0D0D0D]"
                    : "bg-[#181818]"
                }`}
              >
                <div className="flex items-center justify-between text-[11px] text-[#666666]">
                  <span className="font-medium uppercase tracking-wider text-[#A1A1A1]">
                    {entry.speaker === "assistant" ? "Relay" : "You"}
                  </span>
                  {!entry.isFinal ? (
                    <span className="font-mono text-[10px] text-[#666666]">
                      live
                    </span>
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
