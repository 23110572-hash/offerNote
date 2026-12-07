import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";
import { Comments } from "@/components/Comments";
import { wsKey } from "@/components/WorkspaceShell";
import { Badge, Button, Card, Drawer, Empty, ErrorBox, Notice, PageTitle, StatusBadge, Tabs, Textarea } from "@/components/ui";
import { api, post, type ExceptionItem, type Report } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, download, formatDateTime, titleCase } from "@/lib/utils";

const KIND_LABEL: Record<string, string> = {
  missing_field: "Missing field",
  conflict: "Conflicting sources",
  stale_market_data: "Stale market data",
  low_confidence: "Low confidence",
  unsupported_calculation: "Unsupported calculation",
  policy_breach: "Policy breach",
  policy_uncertain: "Policy uncertainty",
  cross_check: "Cross-check failed",
};

type View = "open" | "resolved" | "cleared";

export function ExceptionsPage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isChecker = hasRole(me, "reviewer");
  const [view, setView] = useState<View>("open");
  const [kind, setKind] = useState<string>("all");
  const [open, setOpen] = useState<ExceptionItem | null>(null);
  const [choice, setChoice] = useState<string | null>(null);
  const [rationale, setRationale] = useState("");
  const { data, error } = useQuery({
    queryKey: wsKey(workspaceId, "exceptions"),
    queryFn: () => api<ExceptionItem[]>(`/api/workspaces/${workspaceId}/exceptions`),
  });
  const resolve = useMutation({
    mutationFn: (action: "select_value" | "accept") => post(`/api/exceptions/${open!.id}/resolve`, { action, fact_id: choice ?? undefined, rationale }),
    onSuccess: () => { setOpen(null); setRationale(""); setChoice(null); qc.invalidateQueries({ queryKey: ["ws", workspaceId] }); },
  });
  const report = useMutation({
    mutationFn: () => post<Report>(`/api/workspaces/${workspaceId}/reports/exception_report`),
    onSuccess: (r) => download(`/api/reports/${r.id}/download`),
  });

  const inView = (data ?? []).filter((e) => e.status === view);
  const kinds = [...new Set(inView.map((e) => e.kind))];
  const list = inView.filter((e) => kind === "all" || e.kind === kind);
  const count = (s: View) => (data ?? []).filter((e) => e.status === s).length;

  return (
    <div>
      <PageTitle
        title="Exception Report"
        subtitle="Click an item to resolve it: pick the correct value, or accept it with a reason."
        action={me?.role !== "viewer" && <Button variant="outline" onClick={() => report.mutate()} loading={report.isPending}><Download className="size-4" /> Export Excel</Button>}
      />
      <ErrorBox error={error ?? report.error} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Tabs<View> value={view} onChange={(v) => { setView(v); setKind("all"); }} items={[
          { value: "open", label: `Open (${count("open")})` },
          { value: "resolved", label: `Resolved (${count("resolved")})` },
          { value: "cleared", label: `Cleared (${count("cleared")})` },
        ]} />
        <div className="flex flex-wrap gap-1.5">
          {["all", ...kinds].map((k) => (
            <button key={k} onClick={() => setKind(k)} className={cn("rounded-full border px-3 py-1 text-sm", kind === k ? "border-au-purple bg-au-purple text-white" : "border-slate-300 bg-white hover:bg-slate-50")}>
              {k === "all" ? "All types" : KIND_LABEL[k] ?? titleCase(k)}
            </button>
          ))}
        </div>
      </div>

      <Card className="overflow-hidden">
        <ul className="divide-y divide-slate-100">
          {list.map((e) => (
            <li key={e.id}>
              <button onClick={() => { setOpen(e); setChoice(e.details?.suggested_fact_id ?? null); }} className="flex w-full items-start gap-4 px-6 py-4 text-left hover:bg-slate-50">
                <div className={cn("mt-1.5 size-2.5 shrink-0 rounded-full", e.severity === "critical" ? "bg-red-500" : e.severity === "major" ? "bg-amber-500" : "bg-slate-300")} />
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">{e.title}</div>
                  <div className="mt-0.5 line-clamp-2 text-sm text-slate-600">{e.message}</div>
                  {e.resolution?.rationale && <div className="mt-1 text-sm text-emerald-700">Resolution: {e.resolution.selected_value ?? e.resolution.action} · {e.resolution.rationale}</div>}
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <StatusBadge status={e.severity} />
                  <Badge>{KIND_LABEL[e.kind] ?? e.kind}</Badge>
                </div>
              </button>
            </li>
          ))}
        </ul>
        {list.length === 0 && <Empty>{view === "open" ? "No open exceptions." : "Nothing here."}</Empty>}
      </Card>

      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.title ?? ""}>
        {open && (
          <div className="space-y-5">
            <div className="flex flex-wrap gap-2">
              <StatusBadge status={open.severity} />
              <Badge>{KIND_LABEL[open.kind] ?? open.kind}</Badge>
              <StatusBadge status={open.status} />
            </div>
            <p>{open.message}</p>
            <div className="text-xs text-slate-400">First seen {formatDateTime(open.created_at)}</div>

            {open.details?.candidates && (
              <div>
                <div className="mb-2 text-sm font-semibold">Values found</div>
                {open.details.hierarchy && <div className="mb-2 text-xs text-slate-500">Source hierarchy: {open.details.hierarchy}</div>}
                <div className="space-y-2">
                  {open.details.candidates.map((c) => (
                    <label key={c.fact_id} className={cn("flex cursor-pointer items-start gap-3 rounded-xl border p-3", choice === c.fact_id ? "border-au-purple bg-au-purple-light/50" : "border-slate-200")}>
                      {open.kind === "conflict" && open.status === "open" && (
                        <input type="radio" name="cand" className="mt-1.5" checked={choice === c.fact_id} onChange={() => setChoice(c.fact_id)} />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="text-lg font-semibold">{c.value}</span>
                          {open.details?.suggested_fact_id === c.fact_id && <Badge tone="purple">Higher in hierarchy</Badge>}
                        </div>
                        <div className="text-sm text-slate-600">{c.source} · printed “{c.raw_value}”{c.raw_unit && ` (${c.raw_unit})`} · {c.method} · {Math.round(c.confidence * 100)}%</div>
                        {c.document_id && c.page && (
                          <a href={`/api/documents/${c.document_id}/pages/${c.page}/image`} target="_blank" rel="noreferrer" className="text-sm text-au-purple hover:underline">View page {c.page}</a>
                        )}
                      </div>
                    </label>
                  ))}
                </div>
              </div>
            )}

            {open.status === "open" && isChecker && (
              <form className="space-y-3 rounded-xl border border-slate-200 p-4" onSubmit={(e) => { e.preventDefault(); resolve.mutate(open.kind === "conflict" ? "select_value" : "accept"); }}>
                <div className="font-semibold">{open.kind === "conflict" ? "Select the correct value" : "Accept with rationale"}</div>
                {open.kind === "missing_field" && <Notice tone="blue">To fill a missing value, use “Enter value” on the Extracted Data page. Accepting records that it is unavailable.</Notice>}
                <Textarea value={rationale} onChange={(e) => setRationale(e.target.value)} placeholder="Rationale (recorded in the audit trail)" required minLength={3} />
                <ErrorBox error={resolve.error} />
                <Button type="submit" loading={resolve.isPending} disabled={open.kind === "conflict" && !choice}>
                  {open.kind === "conflict" ? "Use selected value" : "Accept"}
                </Button>
              </form>
            )}
            {open.status === "open" && !isChecker && <Notice tone="blue">Only reviewers can resolve exceptions.</Notice>}
            <Comments workspaceId={workspaceId} entityType="exception" entityId={open.id} />
          </div>
        )}
      </Drawer>
    </div>
  );
}
