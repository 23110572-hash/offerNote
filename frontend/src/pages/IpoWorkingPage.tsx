import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet, Sigma } from "lucide-react";
import { useMemo, useState } from "react";
import { useParams } from "react-router";
import { Comments } from "@/components/Comments";
import { wsKey } from "@/components/WorkspaceShell";
import { Badge, Button, Card, CardHeader, Drawer, Empty, ErrorBox, PageTitle, StatusBadge } from "@/components/ui";
import { api, post, type Metric, type Report } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { cn, download, formatDateTime, formatValue } from "@/lib/utils";

const CATEGORIES: [string, string][] = [
  ["profitability", "Profitability"],
  ["growth", "Growth"],
  ["returns", "Returns"],
  ["leverage", "Leverage"],
  ["issue", "Issue structure"],
  ["valuation", "Valuation (upper band)"],
  ["anchor", "Anchor analysis"],
  ["exposure", "Proposed bank investment"],
];

function metricText(m: Metric) {
  if (m.status === "ok") return formatValue(m.value, m.unit);
  return { not_meaningful: "Not meaningful", not_applicable: "Not applicable", unavailable: "Unavailable", error: "Cannot compute" }[m.status] ?? m.status;
}

export function useReports(workspaceId: string) {
  return useQuery({ queryKey: wsKey(workspaceId, "reports"), queryFn: () => api<Report[]>(`/api/workspaces/${workspaceId}/reports`) });
}

export function ReportList({ workspaceId, kinds }: { workspaceId: string; kinds: string[] }) {
  const { data } = useReports(workspaceId);
  const list = (data ?? []).filter((r) => kinds.includes(r.kind));
  if (!list.length) return <Empty>No files generated yet.</Empty>;
  return (
    <ul className="divide-y divide-slate-100">
      {list.map((r) => (
        <li key={r.id} className="flex items-center justify-between gap-3 px-6 py-3 text-sm">
          <div className="min-w-0">
            <div className="truncate font-medium">{r.file_name}</div>
            <div className="text-xs text-slate-500">{formatDateTime(r.created_at)} · {r.created_by}</div>
          </div>
          <div className="flex items-center gap-2">
            {r.stale && <Badge tone="amber">Data changed since</Badge>}
            <a href={`/api/reports/${r.id}/download`} className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-300 px-3 hover:bg-slate-100">
              <Download className="size-4" /> v{r.version}
            </a>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function IpoWorkingPage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [open, setOpen] = useState<Metric | null>(null);
  const { data, error, isLoading } = useQuery({
    queryKey: wsKey(workspaceId, "metrics"),
    queryFn: () => api<Metric[]>(`/api/workspaces/${workspaceId}/metrics`),
  });
  const gen = useMutation({
    mutationFn: () => post<Report>(`/api/workspaces/${workspaceId}/reports/ipo_working`),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: wsKey(workspaceId, "reports") });
      download(`/api/reports/${r.id}/download`);
    },
  });

  const periods = useMemo(() => [...new Set((data ?? []).map((m) => m.period).filter(Boolean))].sort(), [data]);

  return (
    <div>
      <PageTitle
        title="IPO Working"
        subtitle="Click a number to see its formula and inputs."
        action={me?.role !== "viewer" && (
          <Button variant="accent" onClick={() => gen.mutate()} loading={gen.isPending}>
            <FileSpreadsheet className="size-4" /> Generate Excel working
          </Button>
        )}
      />
      <ErrorBox error={error ?? gen.error} />
      {isLoading && <Empty>Loading…</Empty>}
      {data?.length === 0 && <Card><Empty>Calculations appear once data is extracted.</Empty></Card>}

      <div className="space-y-6">
        {CATEGORIES.map(([cat, title]) => {
          const ms = (data ?? []).filter((m) => m.category === cat);
          if (!ms.length) return null;
          const periodic = ms.some((m) => m.period);
          if (periodic) {
            const keys = [...new Map(ms.map((m) => [m.key, m.label.replace(/\s*\(FY\d{4}.*?\)/, "")])).entries()];
            const cols = periods.filter((p) => ms.some((m) => m.period === p));
            return (
              <Card key={cat} className="overflow-hidden">
                <CardHeader title={title} />
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-slate-50 text-left text-xs font-semibold text-slate-500 uppercase">
                      <tr>
                        <th className="px-6 py-2.5">Metric</th>
                        {cols.map((p) => <th key={p} className="px-4 py-2.5 text-right">{ms.find((m) => m.period === p)?.period_label ?? p}</th>)}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {keys.map(([key, label]) => (
                        <tr key={key}>
                          <td className="px-6 py-3 font-medium">{label}</td>
                          {cols.map((p) => {
                            const m = ms.find((x) => x.key === key && x.period === p);
                            return (
                              <td key={p} className="px-4 py-3 text-right">
                                {m ? (
                                  <button onClick={() => setOpen(m)} className={cn("rounded px-1.5 py-0.5 tabular-nums hover:bg-au-purple-light", m.status === "ok" ? "font-semibold" : "text-slate-400 italic")}>
                                    {metricText(m)}
                                  </button>
                                ) : <span className="text-slate-300">—</span>}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            );
          }
          return (
            <Card key={cat} className="overflow-hidden">
              <CardHeader title={title} />
              <div className="grid gap-px bg-slate-100 sm:grid-cols-2 xl:grid-cols-3">
                {ms.map((m) => (
                  <button key={m.id} onClick={() => setOpen(m)} className="bg-white px-6 py-4 text-left transition hover:bg-au-purple-light/40">
                    <div className="text-sm text-slate-500">{m.label}</div>
                    <div className={cn("mt-1 text-xl tabular-nums", m.status === "ok" ? "font-semibold" : "text-slate-400 italic")}>{metricText(m)}</div>
                    {m.status !== "ok" && m.message && <div className="mt-1 line-clamp-2 text-xs text-slate-500">{m.message}</div>}
                  </button>
                ))}
              </div>
            </Card>
          );
        })}

        <Card>
          <CardHeader title="Downloaded workings" />
          <ReportList workspaceId={workspaceId} kinds={["ipo_working"]} />
        </Card>
      </div>

      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.label ?? ""}>
        {open && (
          <div className="space-y-5">
            <div className="flex items-center gap-3">
              <div className="text-3xl font-semibold tabular-nums">{metricText(open)}</div>
              <StatusBadge status={open.status} />
            </div>
            {open.message && <div className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{open.message}</div>}
            <div className="rounded-xl bg-slate-50 p-4">
              <div className="mb-1 flex items-center gap-2 text-xs font-semibold text-slate-500 uppercase"><Sigma className="size-4" /> Formula</div>
              <div className="font-mono text-sm">{open.formula}</div>
              {open.value && <div className="mt-2 font-mono text-xs text-slate-500">Exact: {open.value}</div>}
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold text-slate-500 uppercase">Inputs and source lineage</div>
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {open.inputs.map((i, n) => (
                    <tr key={n}>
                      <td className="py-2 pr-3">
                        <div className="font-medium">{i.label}{i.period && <span className="text-slate-500"> · {i.period}</span>}</div>
                        <div className="text-xs text-slate-500">{i.kind === "metric" ? "System calculation" : i.source ?? i.reason ?? "Not found"}</div>
                      </td>
                      <td className="py-2 text-right font-mono tabular-nums">{i.value ?? "—"}</td>
                      <td className="py-2 pl-3 text-right">{i.uncertain && <Badge tone="amber">Under review</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="text-xs text-slate-400">Computed {formatDateTime(open.computed_at)}</div>
            <Comments workspaceId={workspaceId} entityType="metric" entityId={`${open.key}:${open.period}`} />
          </div>
        )}
      </Drawer>
    </div>
  );
}
