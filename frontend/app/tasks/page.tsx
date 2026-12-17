"use client";

import { useEffect, useState } from "react";

import { fetchTasks } from "@/lib/api";
import type { TaskRecord } from "@/types/voice";

export default function TasksPage() {
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchTasks()
      .then((items) => {
        if (!active) return;
        setTasks(items);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load tasks");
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
          Tasks
        </h1>
        <p className="text-sm text-[#A1A1A1]">
          Operational tasks committed across shifts.
        </p>
      </div>

      {error ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#111111] p-6 text-sm text-[#A1A1A1]">
          {error}
        </div>
      ) : loading ? (
        <div className="rounded-[10px] border border-[#242424] bg-[#111111] p-8 text-center text-xs text-[#A1A1A1]">
          Loading tasks...
        </div>
      ) : tasks.length === 0 ? (
        <section className="rounded-[10px] border border-[#242424] bg-[#111111] p-8 text-center">
          <p className="text-sm font-medium text-[#F5F5F5]">No operational tasks yet</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#A1A1A1]">
            Start a Live Session with Relay to create and confirm operational tasks.
          </p>
        </section>
      ) : (
        <div className="overflow-x-auto rounded-[10px] border border-[#242424] bg-[#111111]">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[#242424] bg-[#0D0D0D] text-[11px] uppercase tracking-wider text-[#666666]">
              <tr>
                <th className="px-4 py-3 font-medium">ID</th>
                <th className="px-4 py-3 font-medium">Task</th>
                <th className="px-4 py-3 font-medium">Location</th>
                <th className="px-4 py-3 font-medium">Asset</th>
                <th className="px-4 py-3 font-medium">Priority</th>
                <th className="px-4 py-3 font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#242424]">
              {tasks.map((task) => (
                <tr key={task.id} className="hover:bg-[#181818]">
                  <td className="px-4 py-3 font-mono text-[#A1A1A1]">#{task.id}</td>
                  <td className="px-4 py-3 font-medium text-[#F5F5F5]">{task.title}</td>
                  <td className="px-4 py-3 text-[#A1A1A1]">{task.location}</td>
                  <td className="px-4 py-3 text-[#A1A1A1]">
                    {task.asset_identifier || "—"}
                  </td>
                  <td className="px-4 py-3 font-mono text-[#A1A1A1]">{task.priority}</td>
                  <td className="px-4 py-3 font-mono text-[#F5F5F5]">{task.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
