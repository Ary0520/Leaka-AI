"use client";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

const DAYS = 14;
const LIMIT = 500;

// The API sends UTC times without a zone marker.
const localDay = (iso: string) => new Date(/Z|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`).toDateString();

/** Passed and failed runs per day for the last two weeks. */
export function ReliabilityChart({ workspaceId }: { workspaceId: string }) {
  const { data, isLoading } = useQuery({
    queryKey: ["reliability", workspaceId],
    queryFn: () => api.listRuns({ limit: LIMIT, workspace_id: workspaceId }),
    refetchInterval: 15_000,
  });

  if (isLoading || !data) return <div className="h-44" />;

  const days = Array.from({ length: DAYS }, (_, i) => {
    const d = new Date();
    d.setDate(d.getDate() - (DAYS - 1 - i));
    const runs = data.filter((r) => localDay(r.created_at) === d.toDateString());
    return {
      label: d.toLocaleDateString(undefined, { day: "numeric", month: "short" }),
      passed: runs.filter((r) => r.status === "completed").length,
      failed: runs.filter((r) => r.status === "failed").length,
    };
  });
  const max = Math.max(...days.map((d) => d.passed + d.failed));

  if (!max) {
    return <div className="text-sm text-muted-foreground py-10 text-center">No runs in the last two weeks.</div>;
  }

  return (
    <figure>
      <div className="flex items-end gap-1.5 h-36">
        {days.map((d) => (
          <div
            key={d.label}
            className="flex-1 h-full flex flex-col justify-end gap-0.5"
            title={`${d.label}: ${d.passed} passed, ${d.failed} failed`}
          >
            {d.failed > 0 && <div className="rounded-sm bg-rose-400" style={{ height: `${(d.failed / max) * 100}%` }} />}
            {d.passed > 0 && <div className="rounded-sm bg-emerald-400" style={{ height: `${(d.passed / max) * 100}%` }} />}
            {d.passed + d.failed === 0 && <div className="h-px bg-muted-foreground/30" />}
          </div>
        ))}
      </div>
      <figcaption className="flex justify-between text-xs text-muted-foreground mt-3">
        <span>{days[0].label}</span>
        <span className="flex gap-4">
          <span className="text-emerald-400">Passed</span>
          <span className="text-rose-400">Failed</span>
        </span>
        <span>{days[DAYS - 1].label}</span>
      </figcaption>
    </figure>
  );
}
