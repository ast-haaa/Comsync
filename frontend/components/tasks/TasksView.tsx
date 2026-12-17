"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Circle,
  Clock,
  Loader2,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";

import { fetchTasks, patchTask } from "@/lib/api";
import { DEFAULT_TIMEZONE, formatDateTimeIST } from "@/lib/format";
import type { TaskPriority, TaskRecord, TaskStatus } from "@/types/voice";

function StatusCell({ status }: { status: TaskStatus }) {
  if (status === "Resolved") {
    return (
      <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#D0D0D0]">
        <CheckCircle2 className="h-3.5 w-3.5 text-[#FFFFFF]" />
        <span>Resolved</span>
      </span>
    );
  }
  if (status === "In Progress") {
    return (
      <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#FFFFFF]">
        <Clock className="h-3.5 w-3.5 text-[#FFFFFF]" />
        <span>In Progress</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#FFFFFF]">
      <Circle className="h-3.5 w-3.5 text-[#D0D0D0]" />
      <span>Open</span>
    </span>
  );
}

export function TasksView() {
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [priorityFilter, setPriorityFilter] = useState<string>("");

  const [selectedTask, setSelectedTask] = useState<TaskRecord | null>(null);
  const [editStatus, setEditStatus] = useState<TaskStatus>("Open");
  const [editPriority, setEditPriority] = useState<TaskPriority>("Medium");
  const [editDescription, setEditDescription] = useState<string>("");
  const [editNotes, setEditNotes] = useState<string>("");
  const [savingId, setSavingId] = useState<number | null>(null);
  const [saveFeedback, setSaveFeedback] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const loadTasks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchTasks({
        status: (statusFilter || undefined) as TaskStatus | undefined,
        priority: (priorityFilter || undefined) as TaskPriority | undefined,
        q: searchQuery.trim() || undefined,
      });
      setTasks(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load tasks.");
    } finally {
      setLoading(false);
    }
  }, [priorityFilter, searchQuery, statusFilter]);

  useEffect(() => {
    let active = true;
    const handle = window.setTimeout(() => {
      fetchTasks({
        status: (statusFilter || undefined) as TaskStatus | undefined,
        priority: (priorityFilter || undefined) as TaskPriority | undefined,
        q: searchQuery.trim() || undefined,
      })
        .then((data) => {
          if (!active) return;
          setTasks(data);
          setError(null);
        })
        .catch((err) => {
          if (!active) return;
          setError(err instanceof Error ? err.message : "Failed to load tasks.");
        })
        .finally(() => {
          if (!active) return;
          setLoading(false);
        });
    }, 150);

    return () => {
      active = false;
      window.clearTimeout(handle);
    };
  }, [priorityFilter, searchQuery, statusFilter]);

  function openDetails(task: TaskRecord) {
    setSelectedTask(task);
    setEditStatus(task.status);
    setEditPriority(task.priority);
    setEditDescription(task.description);
    setEditNotes(task.resolution_notes || "");
    setSaveFeedback(null);
    setSaveError(null);
  }

  async function handleQuickStatus(task: TaskRecord, nextStatus: TaskStatus) {
    setSavingId(task.id);
    setError(null);
    try {
      const updated = await patchTask(task.id, { status: nextStatus });
      setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      if (selectedTask?.id === updated.id) {
        openDetails(updated);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status.");
    } finally {
      setSavingId(null);
    }
  }

  async function handleSaveDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedTask) return;

    setSavingId(selectedTask.id);
    setSaveError(null);
    setSaveFeedback(null);

    try {
      const updated = await patchTask(selectedTask.id, {
        status: editStatus,
        priority: editPriority,
        description: editDescription,
        resolution_notes: editNotes,
      });
      setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setSelectedTask(updated);
      setSaveFeedback(`Saved changes to task #${updated.id}.`);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save changes.");
    } finally {
      setSavingId(null);
    }
  }

  return (
    <div className="space-y-5">
      {/* Compact filter bar */}
      <div className="flex flex-col gap-3 rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-3.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.05)] sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#8F8F8F]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by title, location, or asset..."
            aria-label="Search tasks"
            className="w-full rounded-lg border border-[#2E2E2E] bg-[#0A0A0A] py-1.5 pl-9 pr-3 text-xs text-[#FFFFFF] placeholder-[#828282] outline-none transition-colors focus:border-[#FFFFFF]"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 text-[11px] text-[#8F8F8F]">
            <SlidersHorizontal className="h-3.5 w-3.5" />
          </div>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-[#2E2E2E] bg-[#0A0A0A] px-2.5 py-1.5 text-xs text-[#FFFFFF] outline-none focus:border-[#FFFFFF]"
          >
            <option value="">All statuses</option>
            <option value="Open">Open</option>
            <option value="In Progress">In Progress</option>
            <option value="Resolved">Resolved</option>
          </select>

          <select
            aria-label="Filter by priority"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="rounded-lg border border-[#2E2E2E] bg-[#0A0A0A] px-2.5 py-1.5 text-xs text-[#FFFFFF] outline-none focus:border-[#FFFFFF]"
          >
            <option value="">All priorities</option>
            <option value="High">High</option>
            <option value="Medium">Medium</option>
            <option value="Low">Low</option>
          </select>

          <button
            type="button"
            onClick={() => void loadTasks()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#323232] bg-[#0B0B0B] px-3 py-1.5 text-xs font-medium text-[#FFFFFF] transition-colors hover:bg-[#181818] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-[12px] border border-[#343434] bg-[#101010] p-4 text-xs text-[#FFFFFF]"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-[#D0D0D0]" />
          <span>{error}</span>
        </div>
      ) : null}

      {loading && tasks.length === 0 ? (
        <div className="rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-10 text-center text-xs text-[#D0D0D0]">
          Loading operational tasks...
        </div>
      ) : tasks.length === 0 ? (
        <section className="rounded-[12px] border border-[#2C2C2C] bg-[#101010] p-10 text-center">
          <p className="text-sm font-medium text-[#FFFFFF]">No matching tasks found</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#C4C4C4]">
            {searchQuery || statusFilter || priorityFilter
              ? "Try clearing your active search or status/priority filters."
              : "Start a Live Session with Relay to report operational issues and commit tasks."}
          </p>
        </section>
      ) : (
        <div className="rounded-[12px] border border-[#2C2C2C] bg-[#101010] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]">
          {/* Desktop table layout */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#2A2A2A] bg-[#0B0B0B] text-[11px] uppercase tracking-wider text-[#9A9A9A]">
                <tr>
                  <th className="px-4 py-3 font-medium">ID</th>
                  <th className="px-4 py-3 font-medium">Task</th>
                  <th className="px-4 py-3 font-medium">Location</th>
                  <th className="px-4 py-3 font-medium">Asset</th>
                  <th className="px-4 py-3 font-medium">Priority</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Deadline (IST)</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#262626]">
                {tasks.map((task) => {
                  const isSaving = savingId === task.id;
                  const nextActionStatus: TaskStatus =
                    task.status === "Resolved" ? "Open" : "Resolved";

                  return (
                    <tr
                      key={task.id}
                      className="transition-colors hover:bg-[#171717]"
                    >
                      <td className="px-4 py-3 font-mono tabular-nums text-[#C8C8C8]">
                        #{task.id}
                      </td>
                      <td className="max-w-[260px] px-4 py-3">
                        <button
                          type="button"
                          onClick={() => openDetails(task)}
                          className="text-left font-medium text-[#FFFFFF] hover:underline"
                        >
                          {task.title}
                        </button>
                        <p className="mt-0.5 truncate text-[11px] text-[#A2A2A2]">
                          {task.description}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-[#D4D4D4]">{task.location}</td>
                      <td className="px-4 py-3 text-[#D4D4D4]">
                        {task.asset_identifier || "—"}
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px] text-[#D4D4D4]">
                        {task.priority}
                      </td>
                      <td className="px-4 py-3">
                        <StatusCell status={task.status} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-[11px] tabular-nums text-[#D0D0D0]">
                        {formatDateTimeIST(task.due_at, DEFAULT_TIMEZONE)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isSaving}
                            onClick={() => void handleQuickStatus(task, nextActionStatus)}
                            className="rounded-md border border-[#343434] bg-[#0B0B0B] px-2.5 py-1 text-[11px] font-medium text-[#FFFFFF] transition-colors hover:bg-[#1D1D1D] disabled:opacity-50"
                          >
                            {isSaving
                              ? "Saving"
                              : task.status === "Resolved"
                                ? "Reopen"
                                : "Resolve"}
                          </button>
                          <button
                            type="button"
                            onClick={() => openDetails(task)}
                            className="rounded-md border border-[#2E2E2E] bg-[#0B0B0B] px-2.5 py-1 text-[11px] text-[#D0D0D0] transition-colors hover:bg-[#1D1D1D] hover:text-[#FFFFFF]"
                          >
                            Details
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile compact list layout */}
          <div className="divide-y divide-[#262626] md:hidden">
            {tasks.map((task) => {
              const isSaving = savingId === task.id;
              const nextActionStatus: TaskStatus =
                task.status === "Resolved" ? "Open" : "Resolved";

              return (
                <div key={task.id} className="space-y-2.5 p-4 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <button
                        type="button"
                        onClick={() => openDetails(task)}
                        className="text-left font-medium text-[#FFFFFF]"
                      >
                        <span className="mr-1.5 font-mono text-[#C8C8C8]">
                          #{task.id}
                        </span>
                        {task.title}
                      </button>
                      <p className="mt-0.5 text-[11px] text-[#D0D0D0]">
                        {task.location}
                        {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
                      </p>
                    </div>
                    <span className="shrink-0 font-mono text-[11px] text-[#D4D4D4]">
                      {task.priority}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <StatusCell status={task.status} />
                    <span className="font-mono text-[11px] text-[#A2A2A2]">
                      {formatDateTimeIST(task.due_at, DEFAULT_TIMEZONE)}
                    </span>
                  </div>

                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      disabled={isSaving}
                      onClick={() => void handleQuickStatus(task, nextActionStatus)}
                      className="rounded-md border border-[#343434] bg-[#0B0B0B] px-2.5 py-1 text-[11px] font-medium text-[#FFFFFF]"
                    >
                      {task.status === "Resolved" ? "Reopen" : "Resolve"}
                    </button>
                    <button
                      type="button"
                      onClick={() => openDetails(task)}
                      className="rounded-md border border-[#2E2E2E] bg-[#0B0B0B] px-2.5 py-1 text-[11px] text-[#D0D0D0]"
                    >
                      Details
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Task detail & edit slide-over modal */}
      {selectedTask ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-end bg-[#080808]/80"
          role="dialog"
          aria-modal="true"
          aria-label={`Task #${selectedTask.id} details`}
        >
          <div className="flex h-full w-full max-w-md flex-col justify-between overflow-y-auto border-l border-[#2E2E2E] bg-[#101010] p-6">
            <div className="space-y-5">
              <div className="flex items-start justify-between gap-3 border-b border-[#262626] pb-4">
                <div>
                  <span className="font-mono text-xs text-[#C8C8C8]">
                    Task #{selectedTask.id}
                    {selectedTask.is_demo ? " · Demo" : ""}
                  </span>
                  <h2 className="mt-1 text-base font-semibold text-[#FFFFFF]">
                    {selectedTask.title}
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedTask(null)}
                  aria-label="Close task details"
                  className="rounded-lg border border-[#323232] bg-[#0B0B0B] p-1.5 text-[#D0D0D0] hover:bg-[#1A1A1A] hover:text-[#FFFFFF]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <dl className="grid grid-cols-2 gap-3 rounded-lg border border-[#2C2C2C] bg-[#0B0B0B] p-3.5 text-xs">
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#9A9A9A]">
                    Location
                  </dt>
                  <dd className="mt-0.5 text-[#FFFFFF]">{selectedTask.location}</dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#9A9A9A]">
                    Asset
                  </dt>
                  <dd className="mt-0.5 text-[#FFFFFF]">
                    {selectedTask.asset_identifier || "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#9A9A9A]">
                    Deadline (IST)
                  </dt>
                  <dd className="mt-0.5 font-mono text-[11px] text-[#FFFFFF]">
                    {formatDateTimeIST(selectedTask.due_at, DEFAULT_TIMEZONE)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase tracking-wider text-[#9A9A9A]">
                    Reported By
                  </dt>
                  <dd className="mt-0.5 text-[#FFFFFF]">
                    {selectedTask.reported_by || "Not specified"}
                  </dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-[10px] uppercase tracking-wider text-[#9A9A9A]">
                    Priority Rationale
                  </dt>
                  <dd className="mt-0.5 text-[#D0D0D0]">
                    {selectedTask.priority_reason || "—"}
                  </dd>
                </div>
              </dl>

              <form onSubmit={handleSaveDetails} className="space-y-4">
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="detail-status"
                      className="block text-[11px] uppercase tracking-wider text-[#9E9E9E]"
                    >
                      Status
                    </label>
                    <select
                      id="detail-status"
                      value={editStatus}
                      onChange={(e) => setEditStatus(e.target.value as TaskStatus)}
                      className="w-full rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs text-[#FFFFFF] outline-none focus:border-[#FFFFFF]"
                    >
                      <option value="Open">Open</option>
                      <option value="In Progress">In Progress</option>
                      <option value="Resolved">Resolved</option>
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor="detail-priority"
                      className="block text-[11px] uppercase tracking-wider text-[#9E9E9E]"
                    >
                      Priority
                    </label>
                    <select
                      id="detail-priority"
                      value={editPriority}
                      onChange={(e) => setEditPriority(e.target.value as TaskPriority)}
                      className="w-full rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs text-[#FFFFFF] outline-none focus:border-[#FFFFFF]"
                    >
                      <option value="Low">Low</option>
                      <option value="Medium">Medium</option>
                      <option value="High">High</option>
                    </select>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-description"
                    className="block text-[11px] uppercase tracking-wider text-[#9E9E9E]"
                  >
                    Description
                  </label>
                  <textarea
                    id="detail-description"
                    rows={3}
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    className="w-full rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs leading-relaxed text-[#FFFFFF] outline-none focus:border-[#FFFFFF]"
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-notes"
                    className="block text-[11px] uppercase tracking-wider text-[#9E9E9E]"
                  >
                    Resolution Notes
                  </label>
                  <textarea
                    id="detail-notes"
                    rows={3}
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    placeholder="Add troubleshooting steps or resolution details..."
                    className="w-full rounded-lg border border-[#2E2E2E] bg-[#0B0B0B] px-3 py-2 text-xs leading-relaxed text-[#FFFFFF] placeholder-[#828282] outline-none focus:border-[#FFFFFF]"
                  />
                </div>

                {saveError ? (
                  <p className="rounded-lg border border-[#3C3C3C] bg-[#0B0B0B] px-3 py-2 text-xs text-[#FFFFFF]">
                    {saveError}
                  </p>
                ) : null}

                {saveFeedback ? (
                  <p className="rounded-lg border border-[#3C3C3C] bg-[#0B0B0B] px-3 py-2 text-xs text-[#FFFFFF]">
                    {saveFeedback}
                  </p>
                ) : null}

                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="submit"
                    disabled={savingId === selectedTask.id}
                    className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-[#FFFFFF] px-4 py-2 text-xs font-semibold text-[#080808] hover:bg-[#EAEAEA] disabled:opacity-50"
                  >
                    {savingId === selectedTask.id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : null}
                    <span>Save changes</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedTask(null)}
                    className="rounded-lg border border-[#323232] bg-[#0B0B0B] px-4 py-2 text-xs font-medium text-[#D0D0D0] hover:bg-[#1A1A1A] hover:text-[#FFFFFF]"
                  >
                    Close
                  </button>
                </div>
              </form>
            </div>

            <div className="mt-6 border-t border-[#262626] pt-4 font-mono text-[11px] text-[#9A9A9A]">
              <p>Created: {formatDateTimeIST(selectedTask.created_at, DEFAULT_TIMEZONE)}</p>
              <p className="mt-1">
                Updated: {formatDateTimeIST(selectedTask.updated_at, DEFAULT_TIMEZONE)}
              </p>
              {selectedTask.resolved_at ? (
                <p className="mt-1">
                  Resolved: {formatDateTimeIST(selectedTask.resolved_at, DEFAULT_TIMEZONE)}
                </p>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
