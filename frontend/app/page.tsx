import { VoiceSessionConsole } from "@/components/voice/VoiceSessionConsole";

export default function LiveSessionPage() {
  return (
    <div className="space-y-4">
      <div className="space-y-0.5">
        <h1 className="text-lg font-semibold tracking-tight text-[#F5F5F5] sm:text-xl">
          Shift handover
        </h1>
        <p className="text-xs text-[#A1A1A1] sm:text-sm">
          Pick up where the last shift left off.
        </p>
      </div>

      <VoiceSessionConsole />
    </div>
  );
}
