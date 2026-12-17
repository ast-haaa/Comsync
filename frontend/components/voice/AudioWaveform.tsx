"use client";

import type { VoiceState } from "@/types/voice";

interface AudioWaveformProps {
  level: number;
  state: VoiceState;
  isMuted: boolean;
}

const BAR_WEIGHTS = [
  0.18, 0.28, 0.4, 0.54, 0.68, 0.82, 0.92, 0.98, 1.0, 0.94, 0.88, 0.84,
  0.84, 0.88, 0.94, 1.0, 0.98, 0.92, 0.82, 0.68, 0.54, 0.4, 0.28, 0.18,
];

export function AudioWaveform({ level, state, isMuted }: AudioWaveformProps) {
  const isActive =
    !isMuted &&
    (state === "listening" ||
      state === "speaking" ||
      state === "processing" ||
      state === "awaiting_confirmation");
  const clampedLevel = isActive ? Math.max(0, Math.min(1, level)) : 0;

  const outerScale = 1 + clampedLevel * 0.08;
  const midScale = 1 + clampedLevel * 0.045;
  const outerOpacity = state === "speaking" ? 0.65 : isActive ? 0.4 : 0.16;
  const midOpacity = state === "speaking" ? 0.85 : isActive ? 0.55 : 0.25;

  return (
    <div
      className="relative flex h-48 w-48 items-center justify-center select-none"
      aria-label={`Audio activity meter (${state})`}
    >
      <div
        className="pointer-events-none absolute inset-0 rounded-full border border-[#242424] transition-[transform,opacity] duration-150 ease-out"
        style={{
          transform: `scale(${outerScale})`,
          opacity: outerOpacity,
        }}
      />
      <div
        className="pointer-events-none absolute inset-4 rounded-full border border-[#242424] transition-[transform,opacity] duration-150 ease-out"
        style={{
          transform: `scale(${midScale})`,
          opacity: midOpacity,
        }}
      />
      <div className="pointer-events-none absolute inset-8 rounded-full border border-[#242424] bg-[#0D0D0D]" />

      <div className="relative flex h-16 items-center gap-[2.5px]" aria-hidden="true">
        {BAR_WEIGHTS.map((weight, index) => {
          const dynamicHeight =
            clampedLevel > 0.015
              ? Math.round(5 + clampedLevel * weight * 50)
              : 4;
          const barOpacity =
            state === "speaking"
              ? 0.96
              : isActive && clampedLevel > 0.015
                ? 0.82
                : isMuted
                  ? 0.18
                  : 0.3;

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
