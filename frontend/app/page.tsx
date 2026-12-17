import { MicOff } from "lucide-react";

import { SystemHealthPanel } from "@/components/SystemHealthPanel";

export default function LiveSessionPage() {
  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-xl font-medium tracking-tight text-[#F5F5F5] sm:text-2xl">
          Shift handover
        </h1>
        <p className="text-sm text-[#A1A1A1]">
          Pick up where the last shift left off.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section
          aria-label="Voice interface foundation"
          className="flex flex-col justify-between rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-5"
        >
          <div className="flex items-center justify-between border-b border-[#242424] pb-3">
            <div>
              <p className="text-sm font-medium text-[#F5F5F5]">Relay</p>
              <p className="text-xs text-[#666666]">Voice handover assistant</p>
            </div>
            <span className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 font-mono text-[11px] text-[#A1A1A1]">
              Phase 1 Shell
            </span>
          </div>

          <div className="my-10 flex flex-col items-center justify-center text-center">
            <div className="relative flex h-32 w-32 items-center justify-center rounded-full border border-[#242424] bg-[#0D0D0D]">
              <div className="flex h-22 w-22 items-center justify-center rounded-full border border-[#242424] bg-[#111111]">
                <MicOff className="h-6 w-6 text-[#666666]" />
              </div>
            </div>

            <p className="mt-5 text-sm font-medium text-[#F5F5F5]">
              Voice pipeline not active yet
            </p>
            <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-[#A1A1A1]">
              Live microphone capture, Gemini Live audio streaming, and voice
              turn-taking will be connected in Phase 2.
            </p>
          </div>

          <div className="border-t border-[#242424] pt-4 text-center">
            <p className="text-xs text-[#666666]">
              Foundation verified: monochromatic shell ready for Phase 2 voice transport.
            </p>
          </div>
        </section>

        <section
          aria-label="Operational shell and health diagnostics"
          className="rounded-[10px] border border-[#242424] bg-[#111111] p-6 lg:col-span-7"
        >
          <SystemHealthPanel />
        </section>
      </div>
    </div>
  );
}
