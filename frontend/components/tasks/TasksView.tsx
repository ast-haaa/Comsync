"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Circle,
  Clock,
  Loader2,
  RefreshCw,
  Search,
  X,
} from "lucide-react";

import { fetchTasks, patchTask } from "@/lib/api";
import { DEFAULT_TIMEZONE, formatDateTimeIST } from "@/lib/format";
import type { TaskPriority, TaskRecord, TaskStatus } from "@/types/voice";

function StatusCell({ status }: { status: TaskStatus }) {
  if (status === "Resolved") {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-[#A1A1A1]">
        <CheckCircle2 className="h-3.5 w-3.5 text-[#A1A1A1]" />
        <span>Resolved</span>
      </span>
    );
  }
  if (status === "In Progress") {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-[#F5F5F5]">
        <Clock className="h-3.5 w-3.5 text-[#F5F5F5]" />
        <span>In Progress</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-[#F5F5F5]">
      <Circle className="h-3.5 w-3.5 text-[#A1A1A1]" />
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
  const [editTitle, setEditTitle] = useState<string>("");
  const [editStatus, setEditStatus] = useState<TaskStatus>("Open");
  const [editPriority, setEditPriority] = useState<TaskPriority>("Medium");
  const [editAssignedTo, setEditAssignedTo] = useState<string>("");
  const [editDescription, setEditDescription] = useState<string>("");
  const [editNotes, setEditNotes] = useState<string>("");
  const [quickSavingId, setQuickSavingId] = useState<number | null>(null);
  const [savingDetails, setSavingDetails] = useState<boolean>(false);
  const [saveFeedback, setSaveFeedback] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const fetchSeqRef = useRef<number>(0);

  const syncTasksQuietly = useCallback(async () => {
    const reqId = ++fetchSeqRef.current;
    try {
      const data = await fetchTasks({
        status: (statusFilter || undefined) as TaskStatus | undefined,
        priority: (priorityFilter || undefined) as TaskPriority | undefined,
        q: searchQuery.trim() || undefined,
      });
      if (reqId !== fetchSeqRef.current) return;
      setTasks(data);
      setError(null);
    } catch {
      // Keep current optimistic state synced from PATCH response if silent background refresh fails
    }
  }, [priorityFilter, searchQuery, statusFilter]);

  const loadTasks = useCallback(async () => {
    const reqId = ++fetchSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const data = await fetchTasks({
        status: (statusFilter || undefined) as TaskStatus | undefined,
        priority: (priorityFilter || undefined) as TaskPriority | undefined,
        q: searchQuery.trim() || undefined,
      });
      if (reqId !== fetchSeqRef.current) return;
      setTasks(data);
    } catch (err) {
      if (reqId !== fetchSeqRef.current) return;
      setError(err instanceof Error ? err.message : "Failed to load tasks.");
    } finally {
      if (reqId === fetchSeqRef.current) {
        setLoading(false);
      }
    }
  }, [priorityFilter, searchQuery, statusFilter]);

  useEffect(() => {
    let active = true;
    const reqId = ++fetchSeqRef.current;
    const handle = window.setTimeout(() => {
      fetchTasks({
        status: (statusFilter || undefined) as TaskStatus | undefined,
        priority: (priorityFilter || undefined) as TaskPriority | undefined,
        q: searchQuery.trim() || undefined,
      })
        .then((data) => {
          if (!active || reqId !== fetchSeqRef.current) return;
          setTasks(data);
          setError(null);
        })
        .catch((err) => {
          if (!active || reqId !== fetchSeqRef.current) return;
          setError(err instanceof Error ? err.message : "Failed to load tasks.");
        })
        .finally(() => {
          if (!active || reqId !== fetchSeqRef.current) return;
          setLoading(false);
        });
    }, 120);

    return () => {
      active = false;
      window.clearTimeout(handle);
    };
  }, [priorityFilter, searchQuery, statusFilter]);

  function syncDrawerFields(task: TaskRecord) {
    setSelectedTask(task);
    setEditTitle(task.title);
    setEditStatus(task.status);
    setEditPriority(task.priority);
    setEditAssignedTo(task.assigned_to || "");
    setEditDescription(task.description);
    setEditNotes(task.resolution_notes || "");
  }

  function openDetails(task: TaskRecord) {
    syncDrawerFields(task);
    setSaveFeedback(null);
    setSaveError(null);
  }

  async function handleQuickStatus(task: TaskRecord, nextStatus: TaskStatus) {
    if (quickSavingId !== null) return;
    setQuickSavingId(task.id);
    setError(null);
    try {
      const updated = await patchTask(task.id, { status: nextStatus });
      fetchSeqRef.current += 1;
      setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      if (selectedTask?.id === updated.id) {
        syncDrawerFields(updated);
      }
      void syncTasksQuietly();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update status.");
    } finally {
      setQuickSavingId(null);
    }
  }

  async function handleSaveDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedTask || savingDetails) return;

    const trimmedTitle = editTitle.trim();
    const trimmedDesc = editDescription.trim();
    if (trimmedTitle.length < 2) {
      setSaveError("Title must be at least 2 characters.");
      return;
    }
    if (trimmedDesc.length < 2) {
      setSaveError("Description must be at least 2 characters.");
      return;
    }

    setSavingDetails(true);
    setSaveError(null);
    setSaveFeedback(null);

    try {
      const updated = await patchTask(selectedTask.id, {
        title: trimmedTitle,
        status: editStatus,
        priority: editPriority,
        assigned_to: editAssignedTo.trim() || null,
        description: trimmedDesc,
        resolution_notes: editNotes.trim() || null,
      });
      fetchSeqRef.current += 1;
      setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      syncDrawerFields(updated);
      setSaveFeedback("Changes saved.");
      void syncTasksQuietly();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save changes.");
    } finally {
      setSavingDetails(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 sm:max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#666666]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search tasks..."
            aria-label="Search tasks"
            className="w-full rounded-lg border border-[#242424] bg-[#111111] py-2 pl-9 pr-3 text-xs text-[#F5F5F5] placeholder-[#666666] outline-none transition-colors focus:border-[#F5F5F5]"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-[#242424] bg-[#111111] px-2.5 py-2 text-xs text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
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
            className="rounded-lg border border-[#242424] bg-[#111111] px-2.5 py-2 text-xs text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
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
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#242424] bg-[#111111] px-3 py-2 text-xs font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border border-[#242424] bg-[#111111] p-4 text-xs text-[#F5F5F5]"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-[#A1A1A1]" />
          <span>{error}</span>
        </div>
      ) : null}

      {loading && tasks.length === 0 ? (
        <div className="rounded-xl border border-[#242424] bg-[#111111] p-10 text-center text-xs text-[#A1A1A1]">
          Loading tasks...
        </div>
      ) : tasks.length === 0 ? (
        <section className="rounded-xl border border-[#242424] bg-[#111111] p-10 text-center">
          <p className="text-sm font-medium text-[#F5F5F5]">No tasks found</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#A1A1A1]">
            {searchQuery || statusFilter || priorityFilter
              ? "Clear filters to see all tasks."
              : "Start a Live Session with Relay to report issues and save tasks."}
          </p>
        </section>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#242424] bg-[#111111]">
          {/* Desktop table layout */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#242424] bg-[#0D0D0D] text-[11px] font-medium text-[#A1A1A1]">
                <tr>
                  <th className="px-4 py-3">Task</th>
                  <th className="px-4 py-3">Location</th>
                  <th className="px-4 py-3">Asset</th>
                  <th className="px-4 py-3">Assigned</th>
                  <th className="px-4 py-3">Priority</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Deadline</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#242424]">
                {tasks.map((task) => {
                  const isSaving = quickSavingId === task.id;
                  const nextActionStatus: TaskStatus =
                    task.status === "Resolved" ? "Open" : "Resolved";

                  return (
                    <tr key={task.id} className="transition-colors hover:bg-[#181818]">
                      <td className="max-w-[260px] px-4 py-3.5">
                        <button
                          type="button"
                          onClick={() => openDetails(task)}
                          className="text-left text-sm font-medium text-[#F5F5F5] hover:underline"
                        >
                          {task.title}
                        </button>
                        <p className="mt-0.5 truncate text-xs text-[#A1A1A1]">
                          {task.description}
                        </p>
                      </td>
                      <td className="px-4 py-3.5 text-[#F5F5F5]">{task.location}</td>
                      <td className="px-4 py-3.5 text-[#A1A1A1]">
                        {task.asset_identifier || "—"}
                      </td>
                      <td className="px-4 py-3.5 text-xs">
                        {task.assigned_to ? (
                          <span className="text-[#F5F5F5]">{task.assigned_to}</span>
                        ) : (
                          <span className="text-[#666666]">Unassigned</span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 text-xs text-[#A1A1A1]">
                        {task.priority}
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusCell status={task.status} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-xs tabular-nums text-[#A1A1A1]">
                        {formatDateTimeIST(task.due_at, DEFAULT_TIMEZONE)}
                      </td>
                      <td className="px-4 py-3.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isSaving}
                            onClick={() => void handleQuickStatus(task, nextActionStatus)}
                            className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 text-xs font-medium text-[#F5F5F5] transition-colors hover:bg-[#181818] disabled:opacity-50"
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
                            className="rounded-md px-2.5 py-1 text-xs text-[#A1A1A1] transition-colors hover:bg-[#181818] hover:text-[#F5F5F5]"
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
          <div className="divide-y divide-[#242424] md:hidden">
            {tasks.map((task) => {
              const isSaving = quickSavingId === task.id;
              const nextActionStatus: TaskStatus =
                task.status === "Resolved" ? "Open" : "Resolved";

              return (
                <div key={task.id} className="space-y-2.5 p-4 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <button
                        type="button"
                        onClick={() => openDetails(task)}
                        className="text-left text-sm font-medium text-[#F5F5F5]"
                      >
                        {task.title}
                      </button>
                      <p className="mt-0.5 text-xs text-[#A1A1A1]">{task.description}</p>
                      <p className="mt-0.5 text-[11px] text-[#A1A1A1]">
                        {task.location}
                        {task.asset_identifier ? ` · ${task.asset_identifier}` : ""}
                        {task.assigned_to ? ` · Assigned: ${task.assigned_to}` : " · Unassigned"}
                      </p>
                    </div>
                    <span className="shrink-0 text-xs text-[#A1A1A1]">{task.priority}</span>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <StatusCell status={task.status} />
                    <span className="text-[11px] tabular-nums text-[#666666]">
                      {formatDateTimeIST(task.due_at, DEFAULT_TIMEZONE)}
                    </span>
                  </div>

                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      disabled={isSaving}
                      onClick={() => void handleQuickStatus(task, nextActionStatus)}
                      className="rounded-md border border-[#242424] bg-[#0D0D0D] px-2.5 py-1 text-xs font-medium text-[#F5F5F5]"
                    >
                      {task.status === "Resolved" ? "Reopen" : "Resolve"}
                    </button>
                    <button
                      type="button"
                      onClick={() => openDetails(task)}
                      className="rounded-md px-2.5 py-1 text-xs text-[#A1A1A1]"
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

      {/* Task detail slide-over drawer */}
      {selectedTask ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-end bg-[#080808]/80"
          role="dialog"
          aria-modal="true"
          aria-label="Task details"
        >
          <div className="flex h-full w-full max-w-md flex-col justify-between overflow-y-auto border-l border-[#242424] bg-[#111111] p-6">
            <div className="space-y-5">
              <div className="flex items-start justify-between gap-3 border-b border-[#242424] pb-4">
                <div>
                  <h2 className="text-base font-semibold text-[#F5F5F5]">
                    {selectedTask.title}
                  </h2>
                  {selectedTask.is_demo ? (
                    <p className="mt-0.5 text-xs text-[#666666]">Sample task</p>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedTask(null)}
                  aria-label="Close task details"
                  className="rounded-lg border border-[#242424] bg-[#0D0D0D] p-1.5 text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <dl className="grid grid-cols-2 gap-3 rounded-xl border border-[#242424] bg-[#0D0D0D] p-3.5 text-xs">
                <div>
                  <dt className="text-[11px] text-[#666666]">Location</dt>
                  <dd className="mt-0.5 text-[#F5F5F5]">{selectedTask.location}</dd>
                </div>
                <div>
                  <dt className="text-[11px] text-[#666666]">Asset</dt>
                  <dd className="mt-0.5 text-[#F5F5F5]">
                    {selectedTask.asset_identifier || "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-[#666666]">Deadline</dt>
                  <dd className="mt-0.5 tabular-nums text-[#F5F5F5]">
                    {formatDateTimeIST(selectedTask.due_at, DEFAULT_TIMEZONE)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-[#666666]">Reported by</dt>
                  <dd className="mt-0.5 text-[#F5F5F5]">
                    {selectedTask.reported_by || "Not specified"}
                  </dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-[11px] text-[#666666]">Assigned to</dt>
                  <dd className="mt-0.5 text-[#F5F5F5]">
                    {selectedTask.assigned_to || "Unassigned"}
                  </dd>
                </div>
                {selectedTask.priority_reason ? (
                  <div className="col-span-2">
                    <dt className="text-[11px] text-[#666666]">Priority reason</dt>
                    <dd className="mt-0.5 text-[#A1A1A1]">{selectedTask.priority_reason}</dd>
                  </div>
                ) : null}
              </dl>

              <form onSubmit={handleSaveDetails} className="space-y-4">
                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-title"
                    className="block text-xs text-[#A1A1A1]"
                  >
                    Title
                  </label>
                  <input
                    id="detail-title"
                    type="text"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="detail-status"
                      className="block text-xs text-[#A1A1A1]"
                    >
                      Status
                    </label>
                    <select
                      id="detail-status"
                      value={editStatus}
                      onChange={(e) => setEditStatus(e.target.value as TaskStatus)}
                      className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
                    >
                      <option value="Open">Open</option>
                      <option value="In Progress">In Progress</option>
                      <option value="Resolved">Resolved</option>
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor="detail-priority"
                      className="block text-xs text-[#A1A1A1]"
                    >
                      Priority
                    </label>
                    <select
                      id="detail-priority"
                      value={editPriority}
                      onChange={(e) => setEditPriority(e.target.value as TaskPriority)}
                      className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
                    >
                      <option value="Low">Low</option>
                      <option value="Medium">Medium</option>
                      <option value="High">High</option>
                    </select>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-assigned-to"
                    className="block text-xs text-[#A1A1A1]"
                  >
                    Assigned to
                  </label>
                  <input
                    id="detail-assigned-to"
                    type="text"
                    value={editAssignedTo}
                    onChange={(e) => setEditAssignedTo(e.target.value)}
                    placeholder="Unassigned"
                    className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5] placeholder-[#666666] outline-none focus:border-[#F5F5F5]"
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-description"
                    className="block text-xs text-[#A1A1A1]"
                  >
                    Description
                  </label>
                  <textarea
                    id="detail-description"
                    rows={3}
                    value={editDescription}
                    onChange={(e) => setEditDescription(e.target.value)}
                    className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs leading-relaxed text-[#F5F5F5] outline-none focus:border-[#F5F5F5]"
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="detail-notes"
                    className="block text-xs text-[#A1A1A1]"
                  >
                    Resolution notes
                  </label>
                  <textarea
                    id="detail-notes"
                    rows={3}
                    value={editNotes}
                    onChange={(e) => setEditNotes(e.target.value)}
                    placeholder="Add troubleshooting or resolution notes..."
                    className="w-full rounded-lg border border-[#242424] bg-[#0D0D0D] px-3 py-2 text-xs leading-relaxed text-[#F5F5F5] placeholder-[#666666] outline-none focus:border-[#F5F5F5]"
                  />
                </div>

                {saveError ? (
                  <p className="rounded-lg border border-[#343434] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5]">
                    {saveError}
                  </p>
                ) : null}

                {saveFeedback ? (
                  <p className="rounded-lg border border-[#343434] bg-[#0D0D0D] px-3 py-2 text-xs text-[#F5F5F5]">
                    {saveFeedback}
                  </p>
                ) : null}

                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="submit"
                    disabled={savingDetails}
                    className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-[#F5F5F5] px-4 py-2 text-xs font-semibold text-[#080808] hover:bg-[#E2E2E2] disabled:opacity-50"
                  >
                    {savingDetails ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : null}
                    <span>{savingDetails ? "Saving..." : "Save changes"}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedTask(null)}
                    className="rounded-lg border border-[#242424] bg-[#0D0D0D] px-4 py-2 text-xs font-medium text-[#A1A1A1] hover:bg-[#181818] hover:text-[#F5F5F5]"
                  >
                    Close
                  </button>
                </div>
              </form>
            </div>

            <div className="mt-6 border-t border-[#242424] pt-4 text-[11px] tabular-nums text-[#666666]">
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
