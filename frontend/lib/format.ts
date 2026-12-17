import type { HandoverRecord } from "@/types/voice";

export const DEFAULT_TIMEZONE = "Asia/Kolkata";

export function formatDateTimeIST(
  isoString: string | null | undefined,
  timeZone: string = DEFAULT_TIMEZONE
): string {
  if (!isoString) return "—";
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone,
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }).format(new Date(isoString));
  } catch {
    return isoString;
  }
}

export function formatShortTimeIST(
  isoString: string | null | undefined,
  timeZone: string = DEFAULT_TIMEZONE
): string {
  if (!isoString) return "";
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone,
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }).format(new Date(isoString));
  } catch {
    return isoString;
  }
}

export function formatHandoverPlainText(
  handover: HandoverRecord,
  timeZone: string = DEFAULT_TIMEZONE
): string {
  const lines: string[] = [
    `SHIFTRELAY HANDOVER #${handover.id}`,
    `Generated: ${formatDateTimeIST(handover.created_at, timeZone)} (${timeZone})`,
    `Reported by: ${handover.created_by || "Not specified"}`,
    "",
    "SUMMARY",
    handover.summary,
    "",
    `URGENT ISSUES (${handover.urgent_tasks.length})`,
  ];

  if (handover.urgent_tasks.length === 0) {
    lines.push("- None");
  } else {
    for (const item of handover.urgent_tasks) {
      lines.push(
        `- [#${String(item.id ?? "")}] ${String(item.title ?? "")} | ${String(
          item.location ?? ""
        )}${item.asset_identifier ? ` (${String(item.asset_identifier)})` : ""} | Due: ${
          item.due_at ? formatDateTimeIST(String(item.due_at), timeZone) : "No deadline"
        }`
      );
    }
  }

  lines.push("", `PENDING WORK (${handover.pending_tasks.length})`);
  if (handover.pending_tasks.length === 0) {
    lines.push("- None");
  } else {
    for (const item of handover.pending_tasks) {
      lines.push(
        `- [#${String(item.id ?? "")}] ${String(item.title ?? "")} (${String(
          item.priority ?? ""
        )}, ${String(item.status ?? "")}) — ${String(item.location ?? "")}${
          item.asset_identifier ? ` / ${String(item.asset_identifier)}` : ""
        }`
      );
    }
  }

  lines.push("", `COMPLETED WORK (${handover.completed_tasks.length})`);
  if (handover.completed_tasks.length === 0) {
    lines.push("- None");
  } else {
    for (const item of handover.completed_tasks) {
      lines.push(
        `- [#${String(item.id ?? "")}] ${String(item.title ?? "")}${
          item.resolution_notes ? ` — ${String(item.resolution_notes)}` : ""
        }`
      );
    }
  }

  lines.push("", `UNRESOLVED QUESTIONS (${handover.unresolved_questions.length})`);
  if (handover.unresolved_questions.length === 0) {
    lines.push("- None");
  } else {
    for (const q of handover.unresolved_questions) {
      lines.push(`- ${q}`);
    }
  }

  return lines.join("\n");
}
