import { HandoversView } from "@/components/handovers/HandoversView";

export default function HandoversPage() {
  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-xl font-medium tracking-tight text-[#F5F5F5] sm:text-2xl">
          Handovers
        </h1>
        <p className="text-sm text-[#A1A1A1]">
          Chronological shift handover snapshots.
        </p>
      </div>

      <HandoversView />
    </div>
  );
}
