import { TasksView } from "@/components/tasks/TasksView";

export default function TasksPage() {
  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-xl font-semibold tracking-tight text-[#FFFFFF] sm:text-2xl">
          Tasks
        </h1>
        <p className="text-sm text-[#C8C8C8]">
          Operational tasks committed across shifts.
        </p>
      </div>

      <TasksView />
    </div>
  );
}
