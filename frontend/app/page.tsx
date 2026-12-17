import { VoiceSessionConsole } from "@/components/voice/VoiceSessionConsole";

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

      <VoiceSessionConsole />
    </div>
  );
}
