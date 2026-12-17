import { HandoversView } from "@/components/handovers/HandoversView";

export default function HandoversPage() {
  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-xl font-semibold tracking-tight text-[#FFFFFF] sm:text-2xl">
          Handovers
        </h1>
        <p className="text-sm text-[#C8C8C8]">
          Chronological shift handover snapshots.
        </p>
      </div>

      <HandoversView />
    </div>
  );
}
