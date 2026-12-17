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

      <section className="rounded-[10px] border border-[#242424] bg-[#111111] p-8 text-center">
        <p className="text-sm font-medium text-[#F5F5F5]">
          No handover records connected in Phase 1
        </p>
        <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#A1A1A1]">
          The SQLite <span className="font-mono text-[#F5F5F5]">handovers</span> table is
          initialized on the backend. Handover generation and history inspection will be
          wired in Phases 3 and 4.
        </p>
      </section>
    </div>
  );
}
