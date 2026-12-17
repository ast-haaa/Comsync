import { TasksView } from "@/components/tasks/TasksView";

export default function TasksPage() {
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

      <TasksView />
    </div>
  );
}
