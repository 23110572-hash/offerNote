import { useQuery } from "@tanstack/react-query";
import { ArrowRight, FileStack, Plus, Search, UploadCloud } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { useNewIpo } from "@/components/NewIpo";
import { Badge, Button, ErrorBox, Input, StatusBadge } from "@/components/ui";
import { api, type Workspace } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, formatDateTime } from "@/lib/utils";

const ACCENT: Record<Workspace["status"], string> = {
  draft: "from-slate-300 to-slate-200",
  processing: "from-sky-400 to-sky-200",
  in_review: "from-amber-400 to-amber-200",
  approved: "from-emerald-500 to-emerald-300",
  archived: "from-slate-300 to-slate-200",
};

export function DashboardPage() {
  const { data: me } = useMe();
  const { open } = useNewIpo();
  const canCreate = hasRole(me, "analyst");
  const [q, setQ] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["workspaces"], queryFn: () => api<Workspace[]>("/api/workspaces") });
  const shown = (data ?? []).filter((w) => `${w.name} ${w.issuer_name}`.toLowerCase().includes(q.toLowerCase()));

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-[1.7rem] font-semibold tracking-tight">
          IPO appraisals <span className="text-muted">({data?.length ?? 0})</span>
        </h1>
        <div className="flex items-center gap-3">
        <div className="relative w-72">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" className="pl-9" />
        </div>
        {canCreate && (
          <Button onClick={(e) => open(e)}>
            <Plus className="size-4" /> New IPO Appraisal
          </Button>
        )}
        </div>
      </div>

      <ErrorBox error={error} />
      {isLoading && <div className="py-12 text-center text-slate-500">Loading…</div>}

      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {canCreate && (
          <button
            onClick={(e) => open(e)}
            className="group flex min-h-52 flex-col items-center justify-center rounded-2xl border-2 border-dashed border-au-purple/30 bg-white p-6 text-center transition hover:-translate-y-1 hover:border-au-orange hover:bg-au-orange-light/40 hover:shadow-lg"
          >
            <div className="grid size-16 place-items-center rounded-full bg-au-purple-light transition group-hover:scale-110 group-hover:bg-au-orange">
              <UploadCloud className="size-8 text-au-purple transition group-hover:text-white" />
            </div>
            <div className="mt-4 text-lg font-semibold">New appraisal</div>
          </button>
        )}

        {shown.map((ws) => (
          <Link
            key={ws.id}
            to={`/ipo/${ws.id}`}
            className="group relative flex min-h-52 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-1 hover:border-au-purple/40 hover:shadow-xl"
          >
            <div className={cn("absolute inset-x-0 top-0 h-1.5 bg-gradient-to-r", ACCENT[ws.status])} />
            <div className="flex items-start justify-between gap-3">
              <div className="grid size-12 shrink-0 place-items-center rounded-xl bg-au-purple-light text-lg font-bold text-au-purple">
                {ws.issuer_name.slice(0, 1).toUpperCase()}
              </div>
              <StatusBadge status={ws.status} />
            </div>
            <div className="mt-4 min-w-0">
              <div className="truncate text-lg font-semibold text-slate-900 group-hover:text-au-purple">{ws.issuer_name}</div>
              <div className="truncate text-sm text-slate-500">{ws.name}</div>
            </div>
            <div className="mt-auto flex items-center justify-between pt-5 text-sm">
              <div className="flex items-center gap-3 text-slate-500">
                <Badge tone={ws.issue_type === "sme" ? "orange" : "purple"}>{ws.issue_type === "sme" ? "SME" : "Mainboard"}</Badge>
                <span className="flex items-center gap-1">
                  <FileStack className="size-4" /> {ws.document_count}
                </span>
              </div>
              <span className="flex items-center gap-1 font-medium text-au-purple opacity-0 transition group-hover:opacity-100">
                Open <ArrowRight className="size-4 transition group-hover:translate-x-0.5" />
              </span>
            </div>
            <div className="mt-2 text-xs text-slate-400">Updated {formatDateTime(ws.updated_at)}</div>
          </Link>
        ))}
      </div>

      {data && data.length > 0 && shown.length === 0 && <div className="py-12 text-center text-slate-500">No appraisal matches "{q}".</div>}
      {data?.length === 0 && !canCreate && <div className="py-12 text-center text-slate-500">No IPO appraisals yet.</div>}
    </div>
  );
}
