"use client";

import type { VoiceState } from "@/types/voice";

interface AudioWaveformProps {
  level: number;
  state: VoiceState;
  isMuted: boolean;
}

const BAR_WEIGHTS = [
  0.18, 0.24, 0.34, 0.45, 0.58, 0.7, 0.82, 0.92, 0.98, 1.0, 0.95, 0.9, 0.86, 0.86,
  0.9, 0.95, 1.0, 0.98, 0.92, 0.82, 0.7, 0.58, 0.45, 0.34, 0.24, 0.18,
];

export function AudioWaveform({ level, state, isMuted }: AudioWaveformProps) {
  const isActive =
    !isMuted &&
    (state === "listening" ||
      state === "speaking" ||
      state === "processing" ||
      state === "awaiting_confirmation");
  const clampedLevel = isActive ? Math.max(0, Math.min(1, level)) : 0;

  const outerScale = 1 + clampedLevel * 0.085;
  const midScale = 1 + clampedLevel * 0.045;
  const outerOpacity = state === "speaking" ? 0.75 : isActive ? 0.52 : 0.26;
  const midOpacity = state === "speaking" ? 0.92 : isActive ? 0.7 : 0.42;

  return (
    <div
      className="relative flex h-48 w-48 items-center justify-center select-none"
      aria-label={`Audio activity meter (${state})`}
    >
      <div
        className="pointer-events-none absolute inset-0 rounded-full border border-[#343434] transition-[transform,opacity] duration-150 ease-out"
        style={{
          transform: `scale(${outerScale})`,
          opacity: outerOpacity,
        }}
      />
      <div
        className="pointer-events-none absolute inset-4 rounded-full border border-[#3A3A3A] transition-[transform,opacity] duration-150 ease-out"
        style={{
          transform: `scale(${midScale})`,
          opacity: midOpacity,
        }}
      />
      <div className="pointer-events-none absolute inset-8 rounded-full border border-[#333333] bg-[#0D0D0D] shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]" />

      <div className="relative flex h-16 items-center gap-[2.5px]" aria-hidden="true">
        {BAR_WEIGHTS.map((weight, index) => {
          const restHeight = Math.round(5 + weight * 9);
          const dynamicHeight =
            clampedLevel > 0.015
              ? Math.round(restHeight + clampedLevel * weight * 42)
              : restHeight;
          const barOpacity =
            state === "speaking"
              ? 1
              : isActive && clampedLevel > 0.015
                ? 0.92
                : isMuted
                  ? 0.24
                  : 0.52;

          return (
            <span
              key={index}
              className="w-[2px] rounded-full bg-[#FFFFFF] transition-[height,opacity] duration-75 ease-out"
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
