"use client";

import type { VoiceState } from "@/types/voice";

interface AudioWaveformProps {
  level: number;
  state: VoiceState;
  isMuted: boolean;
}

const BAR_WEIGHTS = [
  0.22, 0.34, 0.48, 0.62, 0.78, 0.9, 0.96, 1.0, 0.92, 0.84,
  0.84, 0.92, 1.0, 0.96, 0.9, 0.78, 0.62, 0.48, 0.34, 0.22,
];

export function AudioWaveform({ level, state, isMuted }: AudioWaveformProps) {
  const isActive =
    !isMuted &&
    (state === "listening" || state === "speaking" || state === "processing");
  const clampedLevel = isActive ? Math.max(0, Math.min(1, level)) : 0;

  const ringScale = 1 + clampedLevel * 0.08;
  const ringOpacity = state === "speaking" ? 0.55 : isActive ? 0.35 : 0.16;

  return (
    <div
      className="relative flex h-44 w-44 items-center justify-center select-none"
      aria-label={`Audio activity meter (${state})`}
    >
      <div
        className="pointer-events-none absolute inset-0 rounded-full border border-[#242424] transition-transform duration-150 ease-out"
        style={{
          transform: `scale(${ringScale})`,
          opacity: ringOpacity,
        }}
      />
      <div
        className="pointer-events-none absolute inset-4 rounded-full border border-[#242424] transition-transform duration-150 ease-out"
        style={{
          transform: `scale(${1 + clampedLevel * 0.04})`,
          opacity: Math.min(0.85, ringOpacity + 0.15),
        }}
      />

      <div className="relative flex h-28 w-28 items-center justify-center rounded-full border border-[#242424] bg-[#0D0D0D]">
        <div className="flex h-16 items-center gap-[3px]" aria-hidden="true">
          {BAR_WEIGHTS.map((weight, index) => {
            const dynamicHeight =
              clampedLevel > 0.015
                ? Math.round(6 + clampedLevel * weight * 48)
                : 5;
            const barOpacity =
              state === "speaking"
                ? 0.95
                : isActive && clampedLevel > 0.015
                  ? 0.78
                  : 0.28;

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
    </div>
  );
}
