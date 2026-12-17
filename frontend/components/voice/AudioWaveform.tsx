"use client";

import type { VoiceState } from "@/types/voice";

interface AudioWaveformProps {
  level: number;
  state: VoiceState;
  isMuted: boolean;
  isSaving?: boolean;
}

const BAR_WEIGHTS = [
  0.18, 0.24, 0.34, 0.45, 0.58, 0.7, 0.82, 0.92, 0.98, 1.0, 0.95, 0.9, 0.86, 0.86,
  0.9, 0.95, 1.0, 0.98, 0.92, 0.82, 0.7, 0.58, 0.45, 0.34, 0.24, 0.18,
];

export function AudioWaveform({
  level,
  state,
  isMuted,
  isSaving = false,
}: AudioWaveformProps) {
  const isThinkingOrSaving = isSaving || state === "processing";
  const isAudioReactive = !isMuted && (state === "listening" || state === "speaking");
  const clampedLevel = isAudioReactive ? Math.max(0, Math.min(1, level)) : 0;

  const outerScale =
    state === "awaiting_confirmation" ? 1.03 : 1 + clampedLevel * 0.085;
  const midScale = 1 + clampedLevel * 0.045;
  const outerOpacity =
    state === "speaking"
      ? 0.78
      : state === "awaiting_confirmation"
        ? 0.62
        : isAudioReactive
          ? 0.48
          : 0.24;
  const midOpacity =
    state === "speaking"
      ? 0.92
      : isThinkingOrSaving
        ? 0.72
        : isAudioReactive
          ? 0.64
          : 0.36;

  return (
    <div
      className="relative flex h-40 w-40 items-center justify-center select-none sm:h-44 sm:w-44"
      aria-label={`Audio activity meter (${isSaving ? "saving" : state})`}
    >
      <div
        className={`pointer-events-none absolute inset-0 rounded-full border transition-[transform,opacity,border-color] duration-200 ease-out ${
          state === "awaiting_confirmation" ? "border-[#F5F5F5]/45" : "border-[#242424]"
        }`}
        style={{
          transform: `scale(${outerScale})`,
          opacity: outerOpacity,
        }}
      />
      <div
        className={`pointer-events-none absolute inset-3.5 rounded-full border border-[#2E2E2E] transition-[transform,opacity] duration-200 ease-out ${
          isThinkingOrSaving ? "animate-pulse" : ""
        }`}
        style={{
          transform: `scale(${midScale})`,
          opacity: midOpacity,
        }}
      />
      <div className="pointer-events-none absolute inset-7 rounded-full border border-[#242424] bg-[#0D0D0D]" />

      <div className="relative flex h-14 items-center gap-[2.5px]" aria-hidden="true">
        {BAR_WEIGHTS.map((weight, index) => {
          const restHeight = Math.round(4 + weight * 8);
          const dynamicHeight =
            clampedLevel > 0.015
              ? Math.round(restHeight + clampedLevel * weight * 38)
              : restHeight;
          const barOpacity =
            state === "speaking"
              ? 0.98
              : isAudioReactive && clampedLevel > 0.015
                ? 0.9
                : isThinkingOrSaving
                  ? 0.68
                  : isMuted
                    ? 0.22
                    : 0.45;

          return (
            <span
              key={index}
              className="w-[2px] rounded-full bg-[#F5F5F5] transition-[height,opacity] duration-75 ease-out"
              style={{
                height: `${dynamicHeight}px`,
                opacity: barOpacity,
              }}
            />
          );
        })}
      </div>
    </div>
  );
}
