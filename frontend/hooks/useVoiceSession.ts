"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  cancelProposalApi,
  confirmProposalApi,
  createVoiceSession,
  endVoiceSession,
} from "@/lib/api";
import { APP_CONFIG } from "@/lib/config";
import type {
  PendingProposal,
  ProposalDecision,
  SessionRecord,
  ShiftMode,
  TranscriptEntry,
  VoiceState,
} from "@/types/voice";

const PLAYBACK_SAMPLE_RATE = 24000;

function createAudioContext(preferredSampleRate: number): AudioContext {
  try {
    return new AudioContext({ sampleRate: preferredSampleRate });
  } catch {
    return new AudioContext();
  }
}

function formatMicrophoneError(err: unknown): string {
  if (err instanceof DOMException) {
    if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
      return "Microphone permission denied. Allow microphone access in browser settings or use text fallback.";
    }
    if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
      return "No microphone device found. Connect a microphone or use text fallback.";
    }
    if (err.name === "NotReadableError" || err.name === "TrackStartError") {
      return "Microphone is busy or unavailable in another application.";
    }
    return `Microphone error: ${err.message}`;
  }
  return err instanceof Error ? err.message : "Unable to access microphone.";
}

function mergeTranscriptEntries(
  prev: TranscriptEntry[],
  speaker: "user" | "assistant",
  incomingText: string,
  isFinal: boolean
): TranscriptEntry[] {
  const cleaned = incomingText.replace(/\s+/g, " ");
  const trimmedIncoming = cleaned.trim();
  if (!trimmedIncoming) {
    return prev;
  }

  const last = prev[prev.length - 1];
  if (last && last.speaker === speaker && !last.isFinal) {
    const lastTrimmed = last.text.trim();
    let nextText: string;
    if (lastTrimmed === trimmedIncoming) {
      nextText = last.text;
    } else if (trimmedIncoming.startsWith(lastTrimmed)) {
      nextText = cleaned.trimStart();
    } else if (lastTrimmed.length >= 12 && lastTrimmed.startsWith(trimmedIncoming)) {
      nextText = last.text;
    } else {
      let overlap = 0;
      const maxOverlap = Math.min(lastTrimmed.length, trimmedIncoming.length);
      for (let size = maxOverlap; size >= 6; size -= 1) {
        if (lastTrimmed.endsWith(trimmedIncoming.slice(0, size))) {
          overlap = size;
          break;
        }
      }
      nextText = `${last.text}${trimmedIncoming.slice(overlap)}`;
    }

    return [
      ...prev.slice(0, -1),
      {
        ...last,
        text: nextText,
        isFinal,
      },
    ];
  }

  return [
    ...prev,
    {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      speaker,
      text: cleaned.trimStart(),
      isFinal,
      timestamp: new Date().toISOString(),
    },
  ];
}

function finalizeSpeakerTranscript(
  prev: TranscriptEntry[],
  speaker: "user" | "assistant"
): TranscriptEntry[] {
  const last = prev[prev.length - 1];
  if (!last || last.speaker !== speaker || last.isFinal) {
    return prev;
  }
  return [...prev.slice(0, -1), { ...last, isFinal: true }];
}

function upsertProposal(
  prev: PendingProposal[],
  incoming: PendingProposal
): PendingProposal[] {
  return [
    incoming,
    ...prev
      .filter((p) => p.proposal_id !== incoming.proposal_id)
      .map((p) =>
        p.confirmation_status === "pending"
          ? {
              ...p,
              confirmation_status: "cancelled" as const,
              decision_message: "Updated with newer details.",
            }
          : p
      ),
  ];
}

function applyProposalDecision(
  prev: PendingProposal[],
  decision: ProposalDecision
): PendingProposal[] {
  return prev.map((item) =>
    item.proposal_id === decision.proposal_id
      ? {
          ...item,
          confirmation_status: decision.confirmation_status,
          result_payload: decision.result,
          executing: false,
          decision_message: decision.message,
        }
      : item
  );
}

export function useVoiceSession(onOperationalChange?: () => void) {
  const [voiceState, setVoiceState] = useState<VoiceState>("ready");
  const [session, setSession] = useState<SessionRecord | null>(null);
  const [isMuted, setIsMuted] = useState<boolean>(false);
  const [micAvailable, setMicAvailable] = useState<boolean>(true);
  const [audioLevel, setAudioLevel] = useState<number>(0);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [transcript, setTranscript] = useState<TranscriptEntry[]>([]);
  const [proposals, setProposals] = useState<PendingProposal[]>([]);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [warningMessage, setWarningMessage] = useState<string | null>(null);
  const [activeModel, setActiveModel] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | null>(null);
  const sourceNodeRef = useRef<MediaStreamAudioSourceNode | null>(null);

  const playbackCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const nextPlayTimeRef = useRef<number>(0);
  const rafRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);

  const startingRef = useRef<boolean>(false);
  const mountedRef = useRef<boolean>(true);
  const intentionalCloseRef = useRef<boolean>(false);
  const isMutedRef = useRef<boolean>(false);
  const voiceStateRef = useRef<VoiceState>("ready");
  const sessionIdRef = useRef<string | null>(null);
  const inFlightProposalIdsRef = useRef<Set<string>>(new Set());
  const confirmedProposalIdsRef = useRef<Set<string>>(new Set());
  const playbackCooldownUntilRef = useRef<number>(0);
  const pendingPostPlaybackStateRef = useRef<VoiceState | null>(null);
  const hasPendingProposalRef = useRef<boolean>(false);
  const queuedProposalsRef = useRef<PendingProposal[]>([]);
  const assistantTurnCompleteRef = useRef<boolean>(false);
  const bargeInChunksRef = useRef<number>(0);
  const lastLevelUpdateRef = useRef<number>(0);
  const lastLevelValueRef = useRef<number>(0);
  const onChangeRef = useRef(onOperationalChange);

  useEffect(() => {
    onChangeRef.current = onOperationalChange;
  }, [onOperationalChange]);

  const stopPlaybackQueue = useCallback(() => {
    activeSourcesRef.current.forEach((src) => {
      try {
        src.stop();
        src.disconnect();
      } catch {
        // Source already stopped
      }
    });
    activeSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
  }, []);

  const cleanupResources = useCallback(() => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }

    stopPlaybackQueue();

    if (workletNodeRef.current) {
      try {
        workletNodeRef.current.port.onmessage = null;
        workletNodeRef.current.disconnect();
      } catch {
        // Ignore cleanup errors
      }
      workletNodeRef.current = null;
    }

    if (sourceNodeRef.current) {
      try {
        sourceNodeRef.current.disconnect();
      } catch {
        // Ignore cleanup errors
      }
      sourceNodeRef.current = null;
    }

    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      mediaStreamRef.current = null;
    }

    if (captureCtxRef.current) {
      void captureCtxRef.current.close().catch(() => {});
      captureCtxRef.current = null;
    }

    if (playbackCtxRef.current) {
      void playbackCtxRef.current.close().catch(() => {});
      playbackCtxRef.current = null;
    }
    analyserRef.current = null;

    if (wsRef.current) {
      const ws = wsRef.current;
      wsRef.current = null;
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        try {
          ws.close();
        } catch {
          // Ignore close error
        }
      }
    }

    queuedProposalsRef.current = [];
    assistantTurnCompleteRef.current = false;
    setAudioLevel(0);
    setIsMuted(false);
    isMutedRef.current = false;
  }, [stopPlaybackQueue]);

  const flushQueuedProposals = useCallback(() => {
    const queued = queuedProposalsRef.current;
    if (queued.length === 0) {
      return false;
    }
    queuedProposalsRef.current = [];
    setProposals((prev) => {
      let next = prev;
      for (let i = queued.length - 1; i >= 0; i -= 1) {
        next = upsertProposal(next, queued[i]);
      }
      hasPendingProposalRef.current = next.some(
        (p) => p.confirmation_status === "pending"
      );
      return next;
    });
    return true;
  }, []);

  const publishAudioLevel = useCallback((rawLevel: number, force = false) => {
    const clamped = Math.min(1, Math.max(0, rawLevel));
    const quantized = clamped < 0.015 ? 0 : clamped;
    const now = performance.now();
    const prev = lastLevelValueRef.current;

    if (quantized === 0) {
      if (prev !== 0) {
        lastLevelValueRef.current = 0;
        lastLevelUpdateRef.current = now;
        setAudioLevel(0);
      }
      return;
    }

    if (
      force ||
      (now - lastLevelUpdateRef.current >= 55 && Math.abs(quantized - prev) > 0.025)
    ) {
      lastLevelValueRef.current = quantized;
      lastLevelUpdateRef.current = now;
      setAudioLevel(quantized);
    }
  }, []);

  const schedulePlaybackChunk = useCallback((pcmArrayBuffer: ArrayBuffer) => {
    const playbackCtx = playbackCtxRef.current;
    const analyser = analyserRef.current;
    if (!playbackCtx || !analyser) {
      return;
    }

    const evenByteLength = pcmArrayBuffer.byteLength - (pcmArrayBuffer.byteLength % 2);
    if (evenByteLength <= 0) {
      return;
    }

    const int16 = new Int16Array(pcmArrayBuffer, 0, evenByteLength / 2);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i += 1) {
      float32[i] = int16[i] / 32768;
    }

    const audioBuffer = playbackCtx.createBuffer(1, float32.length, PLAYBACK_SAMPLE_RATE);
    audioBuffer.copyToChannel(float32, 0);

    const source = playbackCtx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(analyser);

    const startTime = Math.max(playbackCtx.currentTime + 0.02, nextPlayTimeRef.current);
    nextPlayTimeRef.current = startTime + audioBuffer.duration;

    if (voiceStateRef.current !== "speaking") {
      assistantTurnCompleteRef.current = false;
      voiceStateRef.current = "speaking";
      setVoiceState("speaking");
    }

    activeSourcesRef.current.add(source);
    source.onended = () => {
      activeSourcesRef.current.delete(source);
      if (activeSourcesRef.current.size === 0) {
        playbackCooldownUntilRef.current = Date.now() + 350;
        publishAudioLevel(0, true);
        if (assistantTurnCompleteRef.current) {
          flushQueuedProposals();
        }
        const queuedState = pendingPostPlaybackStateRef.current;
        if (queuedState) {
          pendingPostPlaybackStateRef.current = null;
          const resolvedNext: VoiceState =
            queuedState === "listening" && hasPendingProposalRef.current
              ? "awaiting_confirmation"
              : queuedState;
          voiceStateRef.current = resolvedNext;
          setVoiceState(resolvedNext);
        } else if (
          hasPendingProposalRef.current &&
          voiceStateRef.current === "speaking"
        ) {
          voiceStateRef.current = "awaiting_confirmation";
          setVoiceState("awaiting_confirmation");
        }
      }
    };
    source.start(startTime);
  }, [flushQueuedProposals, publishAudioLevel]);

  const startPlaybackMeter = useCallback(() => {
    if (rafRef.current !== null) {
      return;
    }
    const dataArray = new Uint8Array(128);

    const tick = () => {
      const analyser = analyserRef.current;
      if (analyser && activeSourcesRef.current.size > 0) {
        analyser.getByteTimeDomainData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i += 1) {
          const normalized = (dataArray[i] - 128) / 128;
          sum += normalized * normalized;
        }
        const rms = Math.sqrt(sum / dataArray.length);
        publishAudioLevel(rms * 3.2);
      } else if (
        isMutedRef.current ||
        voiceStateRef.current === "ready" ||
        voiceStateRef.current === "disconnected"
      ) {
        publishAudioLevel(0, true);
      }
      rafRef.current = window.requestAnimationFrame(tick);
    };

    rafRef.current = window.requestAnimationFrame(tick);
  }, [publishAudioLevel]);

  const startSession = useCallback(
    async (
      mode: ShiftMode,
      displayName?: string,
      options?: { textOnly?: boolean }
    ) => {
      if (startingRef.current || wsRef.current) {
        return;
      }

      startingRef.current = true;
      intentionalCloseRef.current = false;
      playbackCooldownUntilRef.current = 0;
      pendingPostPlaybackStateRef.current = null;
      hasPendingProposalRef.current = false;
      queuedProposalsRef.current = [];
      assistantTurnCompleteRef.current = false;
      bargeInChunksRef.current = 0;
      lastLevelUpdateRef.current = 0;
      lastLevelValueRef.current = 0;
      inFlightProposalIdsRef.current.clear();
      confirmedProposalIdsRef.current.clear();
      setErrorMessage(null);
      setWarningMessage(null);
      setTranscript([]);
      setProposals([]);
      setElapsedSeconds(0);
      setVoiceState("connecting");
      voiceStateRef.current = "connecting";

      const useMic = !options?.textOnly;

      try {
        const playbackCtx = createAudioContext(PLAYBACK_SAMPLE_RATE);
        if (playbackCtx.state === "suspended") {
          await playbackCtx.resume();
        }
        const analyser = playbackCtx.createAnalyser();
        analyser.fftSize = 256;
        analyser.connect(playbackCtx.destination);
        playbackCtxRef.current = playbackCtx;
        analyserRef.current = analyser;
        startPlaybackMeter();

        if (!mountedRef.current || intentionalCloseRef.current) {
          cleanupResources();
          return;
        }

        if (useMic) {
          if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error(
              "Browser microphone capture requires HTTPS or localhost. You can continue using text fallback."
            );
          }

          let stream: MediaStream;
          try {
            stream = await navigator.mediaDevices.getUserMedia({
              audio: {
                echoCancellation: true,
                noiseSuppression: true,
                autoGainControl: true,
                channelCount: 1,
              },
            });
          } catch (micErr) {
            setMicAvailable(false);
            throw new Error(formatMicrophoneError(micErr));
          }

          if (!mountedRef.current || intentionalCloseRef.current) {
            stream.getTracks().forEach((track) => track.stop());
            cleanupResources();
            return;
          }

          setMicAvailable(true);
          mediaStreamRef.current = stream;

          const captureCtx = createAudioContext(16000);
          if (captureCtx.state === "suspended") {
            await captureCtx.resume();
          }
          captureCtxRef.current = captureCtx;

          await captureCtx.audioWorklet.addModule("/audio-worklet-processor.js");
          if (!mountedRef.current || intentionalCloseRef.current) {
            cleanupResources();
            return;
          }
          const sourceNode = captureCtx.createMediaStreamSource(stream);
          const workletNode = new AudioWorkletNode(captureCtx, "pcm-capture-processor");

          workletNode.port.onmessage = (event) => {
            if (event.data?.type !== "audio") {
              return;
            }
            if (isMutedRef.current) {
              bargeInChunksRef.current = 0;
              return;
            }

            const micLevel = Number(event.data.level || 0);
            const activelyPlaying = activeSourcesRef.current.size > 0;
            const inTailCooldown = !activelyPlaying && Date.now() < playbackCooldownUntilRef.current;

            if (activelyPlaying) {
              if (micLevel >= 0.08) {
                bargeInChunksRef.current += 1;
              } else {
                bargeInChunksRef.current = 0;
              }
              if (bargeInChunksRef.current < 2) {
                return;
              }
            } else if (inTailCooldown) {
              bargeInChunksRef.current = 0;
              if (micLevel < 0.06) {
                return;
              }
            } else {
              bargeInChunksRef.current = 0;
            }

            const socket = wsRef.current;
            if (socket && socket.readyState === WebSocket.OPEN) {
              socket.send(event.data.pcmBuffer);
            }
            if (!activelyPlaying) {
              publishAudioLevel(micLevel * 4.5);
            }
          };

          const silentGain = captureCtx.createGain();
          silentGain.gain.value = 0;
          sourceNode.connect(workletNode);
          workletNode.connect(silentGain);
          silentGain.connect(captureCtx.destination);

          sourceNodeRef.current = sourceNode;
          workletNodeRef.current = workletNode;
        } else {
          setMicAvailable(false);
        }

        const created = await createVoiceSession(mode, displayName);
        if (!mountedRef.current || intentionalCloseRef.current) {
          void endVoiceSession(created.id).catch(() => {});
          cleanupResources();
          return;
        }
        setSession(created);
        sessionIdRef.current = created.id;

        const wsUrl = `${APP_CONFIG.wsBaseUrl}/ws/voice/${encodeURIComponent(created.id)}`;
        const ws = new WebSocket(wsUrl);
        ws.binaryType = "arraybuffer";
        wsRef.current = ws;

        timerRef.current = window.setInterval(() => {
          setElapsedSeconds((prev) => prev + 1);
        }, 1000);

        ws.onmessage = (event) => {
          if (event.data instanceof ArrayBuffer) {
            schedulePlaybackChunk(event.data);
            return;
          }

          if (typeof event.data !== "string") {
            return;
          }

          try {
            const payload = JSON.parse(event.data) as {
              type: string;
              state?: VoiceState;
              speaker?: "user" | "assistant";
              text?: string;
              is_final?: boolean;
              message?: string;
              model?: string;
              proposal_id?: string;
              proposal?: PendingProposal;
              decision?: ProposalDecision;
            };

            if (payload.type === "status" && payload.state) {
              if (payload.model) {
                setActiveModel(payload.model);
              }
              const waitingOnProposalSpeech =
                queuedProposalsRef.current.length > 0 && !assistantTurnCompleteRef.current;
              if (payload.state === "speaking") {
                assistantTurnCompleteRef.current = false;
                pendingPostPlaybackStateRef.current = null;
                voiceStateRef.current = "speaking";
                setVoiceState("speaking");
                setTranscript((prev) => finalizeSpeakerTranscript(prev, "user"));
              } else if (
                (activeSourcesRef.current.size > 0 || waitingOnProposalSpeech) &&
                (payload.state === "listening" ||
                  payload.state === "awaiting_confirmation" ||
                  payload.state === "action_completed")
              ) {
                pendingPostPlaybackStateRef.current = payload.state;
              } else {
                pendingPostPlaybackStateRef.current = null;
                const resolvedState: VoiceState =
                  payload.state === "listening" && hasPendingProposalRef.current
                    ? "awaiting_confirmation"
                    : payload.state;
                voiceStateRef.current = resolvedState;
                setVoiceState(resolvedState);
              }
            } else if (payload.type === "transcript" && payload.speaker && payload.text) {
              const speaker = payload.speaker;
              const text = payload.text;
              const isFinal = Boolean(payload.is_final);
              setTranscript((prev) => mergeTranscriptEntries(prev, speaker, text, isFinal));
            } else if (payload.type === "transcript_finalize" && payload.speaker) {
              const targetSpeaker = payload.speaker;
              setTranscript((prev) => finalizeSpeakerTranscript(prev, targetSpeaker));
            } else if (payload.type === "proposal_created" && payload.proposal) {
              const incoming = payload.proposal;
              assistantTurnCompleteRef.current = false;
              queuedProposalsRef.current = upsertProposal(queuedProposalsRef.current, incoming);
            } else if (payload.type === "proposal_executing" && payload.proposal_id) {
              const targetId = payload.proposal_id;
              if (queuedProposalsRef.current.some((p) => p.proposal_id === targetId)) {
                queuedProposalsRef.current = queuedProposalsRef.current.map((p) =>
                  p.proposal_id === targetId ? { ...p, executing: true } : p
                );
                flushQueuedProposals();
              }
              setProposals((prev) =>
                prev.map((p) =>
                  p.proposal_id === targetId ? { ...p, executing: true } : p
                )
              );
            } else if (payload.type === "proposal_resolved" && payload.decision) {
              const decision = payload.decision;
              const isNewConfirmation =
                decision.confirmation_status === "confirmed" &&
                !confirmedProposalIdsRef.current.has(decision.proposal_id);
              if (decision.confirmation_status === "confirmed") {
                confirmedProposalIdsRef.current.add(decision.proposal_id);
              }
              if (queuedProposalsRef.current.some((p) => p.proposal_id === decision.proposal_id)) {
                queuedProposalsRef.current = applyProposalDecision(
                  queuedProposalsRef.current,
                  decision
                );
                flushQueuedProposals();
              }
              setProposals((prev) => {
                const next = applyProposalDecision(prev, decision);
                hasPendingProposalRef.current = next.some(
                  (p) => p.confirmation_status === "pending"
                );
                return next;
              });
              if (isNewConfirmation) {
                onChangeRef.current?.();
              }
            } else if (payload.type === "proposal_failed" && payload.proposal_id) {
              const targetId = payload.proposal_id;
              const failMsg = payload.message || "Failed to execute proposal.";
              if (queuedProposalsRef.current.some((p) => p.proposal_id === targetId)) {
                queuedProposalsRef.current = queuedProposalsRef.current.map((p) =>
                  p.proposal_id === targetId
                    ? {
                        ...p,
                        executing: false,
                        confirmation_status: "failed" as const,
                        decision_message: failMsg,
                      }
                    : p
                );
                flushQueuedProposals();
              }
              setProposals((prev) => {
                const next = prev.map((p) =>
                  p.proposal_id === targetId
                    ? {
                        ...p,
                        executing: false,
                        confirmation_status: "failed" as const,
                        decision_message: failMsg,
                      }
                    : p
                );
                hasPendingProposalRef.current = next.some(
                  (p) => p.confirmation_status === "pending"
                );
                return next;
              });
              setErrorMessage(failMsg);
            } else if (payload.type === "turn_complete") {
              assistantTurnCompleteRef.current = true;
              setTranscript((prev) => finalizeSpeakerTranscript(prev, "assistant"));
              if (activeSourcesRef.current.size === 0) {
                const flushed = flushQueuedProposals();
                if (flushed && hasPendingProposalRef.current) {
                  pendingPostPlaybackStateRef.current = null;
                  voiceStateRef.current = "awaiting_confirmation";
                  setVoiceState("awaiting_confirmation");
                }
              }
            } else if (payload.type === "interrupted") {
              assistantTurnCompleteRef.current = true;
              pendingPostPlaybackStateRef.current = null;
              playbackCooldownUntilRef.current = 0;
              stopPlaybackQueue();
              flushQueuedProposals();
              setTranscript((prev) => finalizeSpeakerTranscript(prev, "assistant"));
              const nextState: VoiceState = hasPendingProposalRef.current
                ? "awaiting_confirmation"
                : "listening";
              voiceStateRef.current = nextState;
              setVoiceState(nextState);
            } else if (payload.type === "warning" && payload.message) {
              setWarningMessage(payload.message);
            } else if (payload.type === "error" && payload.message) {
              flushQueuedProposals();
              setErrorMessage(payload.message);
              voiceStateRef.current = "error";
              setVoiceState("error");
            }
          } catch {
            // Ignore malformed JSON frames
          }
        };

        ws.onerror = () => {
          if (!intentionalCloseRef.current) {
            setErrorMessage("WebSocket connection error while communicating with voice backend.");
            voiceStateRef.current = "error";
            setVoiceState("error");
          }
        };

        ws.onclose = () => {
          const wasError = voiceStateRef.current === "error";
          if (!intentionalCloseRef.current) {
            flushQueuedProposals();
          } else {
            queuedProposalsRef.current = [];
          }
          cleanupResources();
          if (!wasError) {
            voiceStateRef.current = "disconnected";
            setVoiceState("disconnected");
          }
          if (sessionIdRef.current) {
            const endedId = sessionIdRef.current;
            sessionIdRef.current = null;
            void endVoiceSession(endedId).catch(() => {});
          }
        };
      } catch (err) {
        cleanupResources();
        if (sessionIdRef.current) {
          void endVoiceSession(sessionIdRef.current).catch(() => {});
          sessionIdRef.current = null;
        }
        setErrorMessage(err instanceof Error ? err.message : "Failed to start voice session.");
        voiceStateRef.current = "error";
        setVoiceState("error");
      } finally {
        startingRef.current = false;
      }
    },
    [
      cleanupResources,
      flushQueuedProposals,
      publishAudioLevel,
      schedulePlaybackChunk,
      startPlaybackMeter,
      stopPlaybackQueue,
    ]
  );

  const toggleMute = useCallback(() => {
    const nextMuted = !isMutedRef.current;
    isMutedRef.current = nextMuted;
    setIsMuted(nextMuted);

    if (workletNodeRef.current) {
      workletNodeRef.current.port.postMessage({ type: "mute", muted: nextMuted });
    }
    if (nextMuted) {
      setAudioLevel(0);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: "audio_stream_end" }));
      }
    }
  }, []);

  const sendTextFallback = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || wsRef.current?.readyState !== WebSocket.OPEN) {
        return false;
      }
      pendingPostPlaybackStateRef.current = null;
      playbackCooldownUntilRef.current = 0;
      stopPlaybackQueue();
      flushQueuedProposals();
      wsRef.current.send(JSON.stringify({ type: "text_input", text: trimmed }));
      return true;
    },
    [flushQueuedProposals, stopPlaybackQueue]
  );

  const confirmProposal = useCallback(
    async (proposalId: string) => {
      if (inFlightProposalIdsRef.current.has(proposalId)) {
        return;
      }
      inFlightProposalIdsRef.current.add(proposalId);
      pendingPostPlaybackStateRef.current = null;
      playbackCooldownUntilRef.current = 0;
      stopPlaybackQueue();
      setProposals((prev) =>
        prev.map((item) =>
          item.proposal_id === proposalId ? { ...item, executing: true } : item
        )
      );
      try {
        const decision = await confirmProposalApi(proposalId);
        const isNewConfirmation =
          decision.confirmation_status === "confirmed" &&
          !confirmedProposalIdsRef.current.has(proposalId);
        if (decision.confirmation_status === "confirmed") {
          confirmedProposalIdsRef.current.add(proposalId);
        }
        setProposals((prev) => applyProposalDecision(prev, decision));
        if (isNewConfirmation) {
          onChangeRef.current?.();
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Confirmation failed.";
        setProposals((prev) =>
          prev.map((item) =>
            item.proposal_id === proposalId
              ? {
                  ...item,
                  executing: false,
                  confirmation_status: "failed",
                  decision_message: msg,
                }
              : item
          )
        );
        setErrorMessage(msg);
      } finally {
        inFlightProposalIdsRef.current.delete(proposalId);
      }
    },
    [stopPlaybackQueue]
  );

  const cancelProposal = useCallback(
    async (proposalId: string) => {
      if (inFlightProposalIdsRef.current.has(proposalId)) {
        return;
      }
      inFlightProposalIdsRef.current.add(proposalId);
      pendingPostPlaybackStateRef.current = null;
      playbackCooldownUntilRef.current = 0;
      stopPlaybackQueue();
      setProposals((prev) =>
        prev.map((item) =>
          item.proposal_id === proposalId ? { ...item, executing: true } : item
        )
      );
      try {
        const decision = await cancelProposalApi(proposalId);
        setProposals((prev) => applyProposalDecision(prev, decision));
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Cancellation failed.";
        setProposals((prev) =>
          prev.map((item) =>
            item.proposal_id === proposalId ? { ...item, executing: false } : item
          )
        );
        setErrorMessage(msg);
      } finally {
        inFlightProposalIdsRef.current.delete(proposalId);
      }
    },
    [stopPlaybackQueue]
  );

  const endSession = useCallback(async () => {
    intentionalCloseRef.current = true;
    const activeId = sessionIdRef.current;

    if (wsRef.current?.readyState === WebSocket.OPEN) {
      try {
        wsRef.current.send(JSON.stringify({ type: "end_session" }));
      } catch {
        // Ignore send failure on close
      }
    }

    cleanupResources();
    voiceStateRef.current = "disconnected";
    setVoiceState("disconnected");

    if (activeId) {
      sessionIdRef.current = null;
      await endVoiceSession(activeId).catch(() => {});
    }
  }, [cleanupResources]);

  useEffect(() => {
    mountedRef.current = true;

    const handlePageExit = () => {
      intentionalCloseRef.current = true;
      const activeId = sessionIdRef.current;
      cleanupResources();
      if (activeId) {
        sessionIdRef.current = null;
        void endVoiceSession(activeId).catch(() => {});
      }
    };

    window.addEventListener("pagehide", handlePageExit);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("pagehide", handlePageExit);
      handlePageExit();
    };
  }, [cleanupResources]);

  const isSessionActive =
    voiceState === "connecting" ||
    voiceState === "listening" ||
    voiceState === "processing" ||
    voiceState === "speaking" ||
    voiceState === "awaiting_confirmation" ||
    voiceState === "action_completed";

  return {
    voiceState,
    session,
    isMuted,
    micAvailable,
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
  };
}
