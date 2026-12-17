"use client";

import { useEffect, useState } from "react";

import { fetchHandovers } from "@/lib/api";
import type { HandoverRecord } from "@/types/voice";

export default function HandoversPage() {
  const [handovers, setHandovers] = useState<HandoverRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchHandovers()
      .then((items) => {
        if (!active) return;
        setHandovers(items);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load handovers");
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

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

      {error ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#111111] p-6 text-sm text-[#A1A1A1]">
          {error}
        </div>
      ) : loading ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#111111] p-8 text-center text-xs text-[#A1A1A1]">
          Loading handovers...
        </div>
      ) : handovers.length === 0 ? (
        <section className="rounded-[10px] border border-[#242424] bg-[#111111] p-8 text-center">
          <p className="text-sm font-medium text-[#F5F5F5]">No handover snapshots yet</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#A1A1A1]">
            Complete an outgoing shift session with Relay and confirm generating a
            handover snapshot.
          </p>
        </section>
      ) : (
        <div className="divide-y divide-[#242424] rounded-[10px] border border-[#242424] bg-[#111111]">
          {handovers.map((item) => (
            <div key={item.id} className="space-y-2 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs text-[#F5F5F5]">
                  Handover #{item.id}
                  {item.created_by ? ` · ${item.created_by}` : ""}
                </span>
                <span className="font-mono text-xs text-[#666666]">
                  {item.created_at}
                </span>
              </div>
              <p className="text-sm text-[#F5F5F5]">{item.summary}</p>
              <p className="font-mono text-xs text-[#A1A1A1]">
                Pending: {item.pending_tasks.length} · Completed:{" "}
                {item.completed_tasks.length} · Urgent: {item.urgent_tasks.length}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
