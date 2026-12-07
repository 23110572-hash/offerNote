import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookCheck, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { wsKey } from "@/components/WorkspaceShell";
import { Button, Card, CardHeader, Drawer, Empty, ErrorBox, Notice, PageTitle, Progress, StatusBadge, Textarea } from "@/components/ui";
import { api, post, type ComplianceResponse, type ComplianceTest } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, formatDateTime, formatValue } from "@/lib/utils";

const BANNER = {
  pass: { tone: "green", icon: ShieldCheck },
  conditional: { tone: "blue", icon: ShieldCheck },
  manual_review: { tone: "amber", icon: ShieldAlert },
  breach: { tone: "red", icon: ShieldAlert },
  blocked: { tone: "red", icon: ShieldAlert },
} as const;

function Utilisation({ u }: { u: Record<string, string | null> }) {
  const pct = u.utilisation_pct ? Number(u.utilisation_pct) : null;
  return (
    <div className="mt-2 space-y-1.5">
      {pct !== null && <Progress value={pct} tone={pct > 100 ? "red" : pct > 85 ? "orange" : "green"} />}
      <div className="flex flex-wrap gap-x-4 text-xs text-slate-500">
        <span>Limit {formatValue(u.limit_cr, "inr_cr")}</span>
        <span>Utilised {formatValue(u.utilised_cr, "inr_cr")}</span>
        {u.proposed_cr && <span>Proposed {formatValue(u.proposed_cr, "inr_cr")}</span>}
        {u.headroom_cr && <span className={cn(Number(u.headroom_cr) < 0 && "font-semibold text-red-600")}>Headroom {formatValue(u.headroom_cr, "inr_cr")}</span>}
      </div>
    </div>
  );
}

export function CompliancePage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [open, setOpen] = useState<ComplianceTest | null>(null);
  const [note, setNote] = useState("");
  const { data, error, isLoading } = useQuery({
    queryKey: wsKey(workspaceId, "compliance"),
    queryFn: () => api<ComplianceResponse>(`/api/workspaces/${workspaceId}/compliance`),
  });
  const rerun = useMutation({
    mutationFn: () => post(`/api/workspaces/${workspaceId}/analysis/run`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws", workspaceId] }),
  });
  const addNote = useMutation({
    mutationFn: () => post(`/api/workspaces/${workspaceId}/compliance/${open!.rule_id}/notes`, { note }),
    onSuccess: () => {
      setNote("");
      qc.invalidateQueries({ queryKey: wsKey(workspaceId, "compliance") });
    },
  });

  const banner = data ? BANNER[data.conclusion] : null;
  const counts = (data?.tests ?? []).reduce<Record<string, number>>((a, t) => ({ ...a, [t.status]: (a[t.status] ?? 0) + 1 }), {});

  return (
    <div>
      <PageTitle
        title="Policy Compliance"
        subtitle="Click a check to see its evidence. Reviewers can add notes."
        action={<Button variant="outline" onClick={() => rerun.mutate()} loading={rerun.isPending}>Re-run checks</Button>}
      />
      <ErrorBox error={error ?? rerun.error} />
      {isLoading && <Empty>Loading…</Empty>}

      {data && (
        <div className="space-y-6">
          {banner && (
            <Notice tone={banner.tone} icon={<banner.icon className="size-6" />}>
              <div className="text-lg font-semibold">{data.conclusion_text}</div>
              <div className="mt-0.5">
                {data.policy ? <>Policy: {data.policy.name} ({data.policy.version_label}) · verified {formatDateTime(data.policy.verified_at)}</> : "No policy version applied."}
                {data.analysed_at && <> · checked {formatDateTime(data.analysed_at)}</>}
              </div>
            </Notice>
          )}
          {!data.active_policy_id && (
            <Notice tone="red" icon={<BookCheck className="size-5" />}>
              No verified Investment Policy is active, so automated conclusions are blocked.{" "}
              <Link to="/config/policies" className="font-semibold underline">Set up and verify a policy</Link>.
            </Notice>
          )}
          {data.outdated && data.active_policy_id && <Notice tone="amber">A newer policy version is active. Re-run checks to apply it.</Notice>}

          {data.tests.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {(["pass", "fail", "conditional", "manual_review"] as const).filter((s) => counts[s]).map((s) => (
                <span key={s} className="flex items-center gap-1.5 text-sm"><StatusBadge status={s} /> {counts[s]}</span>
              ))}
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-2">
            {data.tests.map((t) => (
              <button key={t.rule_id} onClick={() => setOpen(t)}
                      className={cn("rounded-2xl border bg-white p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md",
                        t.status === "fail" ? "border-red-200" : t.status === "pass" ? "border-emerald-200" : "border-slate-200")}>
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-xs font-semibold text-slate-400">{t.rule_id}</div>
                    <div className="font-semibold">{t.title}</div>
                  </div>
                  <StatusBadge status={t.status} />
                </div>
                <dl className="mt-3 grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1 text-sm">
                  <dt className="text-slate-500">Threshold</dt><dd>{t.threshold || "—"}</dd>
                  <dt className="text-slate-500">Actual</dt><dd className="font-medium">{t.actual || "—"}</dd>
                  <dt className="text-slate-500">Clause</dt><dd className="text-slate-600">{t.clause}</dd>
                </dl>
                {t.message && <div className="mt-2 text-sm text-amber-800">{t.message}</div>}
                {t.utilisation && <Utilisation u={t.utilisation} />}
              </button>
            ))}
          </div>
          {data.tests.length === 0 && data.active_policy_id && <Card><Empty>Checks run once data is extracted.</Empty></Card>}
        </div>
      )}

      <Drawer open={!!open} onClose={() => setOpen(null)} title={open ? `${open.rule_id} · ${open.title}` : ""}>
        {open && (
          <div className="space-y-5">
            <StatusBadge status={open.status} />
            <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-2 text-sm">
              <dt className="text-slate-500">Policy clause</dt><dd>{open.clause}</dd>
              <dt className="text-slate-500">Threshold</dt><dd>{open.threshold}</dd>
              <dt className="text-slate-500">Actual</dt><dd className="font-semibold">{open.actual}</dd>
            </dl>
            {open.message && <Notice tone="amber">{open.message}</Notice>}
            {open.utilisation && <Utilisation u={open.utilisation} />}
            <Card>
              <CardHeader title="Evidence" />
              <ul className="divide-y divide-slate-100 text-sm">
                {open.evidence.map((e, i) => (
                  <li key={i} className="flex justify-between gap-3 px-6 py-2.5">
                    <div>
                      <div className="font-medium">{String(e.label ?? e.field ?? "")}{e.period ? ` · ${e.period}` : ""}</div>
                      <div className="text-xs text-slate-500">{String(e.source ?? e.formula ?? (e.as_of ? `as of ${e.as_of} · ${e.source ?? ""}` : e.reason ?? ""))}</div>
                    </div>
                    <div className="font-mono tabular-nums">{e.value == null ? "—" : String(e.value)}</div>
                  </li>
                ))}
                {open.evidence.length === 0 && <li className="px-6 py-3 text-slate-500">No evidence recorded.</li>}
              </ul>
            </Card>
            <div>
              <div className="mb-2 text-sm font-semibold">Reviewer notes</div>
              <ul className="space-y-2">
                {data?.reviews.filter((r) => r.rule_id === open.rule_id).map((r, i) => (
                  <li key={i} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
                    <div className="text-xs text-slate-500">{r.reviewer} · {formatDateTime(r.created_at)}</div>
                    {r.note}
                  </li>
                ))}
              </ul>
              {hasRole(me, "reviewer") && (
                <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); addNote.mutate(); }}>
                  <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reviewer note on this check" required minLength={2} />
                  <ErrorBox error={addNote.error} />
                  <Button size="sm" type="submit" loading={addNote.isPending}>Add note</Button>
                </form>
              )}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
