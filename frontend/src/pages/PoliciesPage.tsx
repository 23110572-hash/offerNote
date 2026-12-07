import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, FilePlus2, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, Card, CardHeader, Empty, ErrorBox, Input, Label, Notice, PageTitle, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, patch, post, type Policy, type PolicyRule, type SystemStatus } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, formatDateTime } from "@/lib/utils";

interface PoliciesResponse {
  policies: Policy[];
  operators: string[];
  rating_scale: string[];
  exposure_categories: Record<string, string>;
}
interface PolicyDoc {
  id: string;
  file_name: string;
  version_label: string;
  confidentiality: string;
  ai_allowed: boolean;
}

const OUTLOOKS = ["Stable", "Positive", "Negative", "Developing", "Watch"];

function RuleEditor({ rule, onChange, meta, readOnly }: { rule: PolicyRule; onChange: (r: PolicyRule) => void; meta: PoliciesResponse; readOnly: boolean }) {
  const p = rule.params;
  const set = (k: string, v: unknown) => onChange({ ...rule, params: { ...p, [k]: v } });
  return (
    <div className={cn("rounded-xl border p-4", rule.enabled ? "border-slate-200" : "border-dashed border-slate-300 opacity-70")}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Badge tone="purple">{rule.id}</Badge>
          <span className="font-semibold">{rule.title}</span>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={rule.enabled} disabled={readOnly} onChange={(e) => onChange({ ...rule, enabled: e.target.checked })} /> Enabled
        </label>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <div className="sm:col-span-2">
          <Label>Policy clause reference</Label>
          <Input value={rule.clause} disabled={readOnly} onChange={(e) => onChange({ ...rule, clause: e.target.value })}
                 className={cn(rule.clause.includes("verified") || rule.clause.includes("NOT found") ? "border-amber-400" : "")} />
        </div>
        <div>
          <Label>Page</Label>
          <Input type="number" min={1} value={rule.page ?? ""} disabled={readOnly} onChange={(e) => onChange({ ...rule, page: e.target.value ? Number(e.target.value) : null })} />
        </div>
        {rule.operator === "min_rating" && (
          <>
            <div>
              <Label>Minimum rating</Label>
              <Select value={String(p.min_rating)} disabled={readOnly} onChange={(e) => set("min_rating", e.target.value)}>
                {meta.rating_scale.map((r) => <option key={r}>{r}</option>)}
              </Select>
            </div>
            <div className="sm:col-span-2">
              <Label>Allowed outlooks</Label>
              <div className="flex flex-wrap gap-3 pt-2 text-sm">
                {OUTLOOKS.map((o) => {
                  const list = (p.allowed_outlooks as string[]) ?? [];
                  return (
                    <label key={o} className="flex items-center gap-1.5">
                      <input type="checkbox" disabled={readOnly} checked={list.includes(o)}
                             onChange={(e) => set("allowed_outlooks", e.target.checked ? [...list, o] : list.filter((x) => x !== o))} /> {o}
                    </label>
                  );
                })}
              </div>
            </div>
          </>
        )}
        {(rule.operator === "min_value" || rule.operator === "max_value_exclusive") && (
          <div>
            <Label>{rule.operator === "min_value" ? "Minimum" : "Must be below"} ({String(p.unit ?? "")})</Label>
            <Input value={String(p.threshold ?? "")} disabled={readOnly} onChange={(e) => set("threshold", e.target.value)} />
          </div>
        )}
        {rule.operator === "positive_for_periods" && (
          <div>
            <Label>Profitable years required</Label>
            <Input type="number" min={1} max={10} value={Number(p.periods ?? 3)} disabled={readOnly} onChange={(e) => set("periods", Number(e.target.value))} />
          </div>
        )}
        {rule.operator === "exposure_limit" && (
          <>
            <div>
              <Label>Exposure category</Label>
              <Input value={meta.exposure_categories[String(p.category)] ?? String(p.category)} disabled />
            </div>
            <div>
              <Label hint="(blank = from exposure data)">Limit ₹ crore</Label>
              <Input value={String(p.limit_cr ?? "")} disabled={readOnly} onChange={(e) => set("limit_cr", e.target.value)} />
            </div>
          </>
        )}
        {rule.operator === "stop_loss" && (
          <div>
            <Label>Stop-loss %</Label>
            <Input value={String(p.pct ?? "")} disabled={readOnly} onChange={(e) => set("pct", e.target.value)} />
          </div>
        )}
      </div>
    </div>
  );
}

function PolicyDetail({ policy, meta }: { policy: Policy; meta: PoliciesResponse }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [rules, setRules] = useState(policy.rules);
  const [name, setName] = useState(policy.name);
  const [version, setVersion] = useState(policy.version_label);
  const [ref, setRef] = useState(policy.source_reference ?? "");
  const [confirm, setConfirm] = useState("");
  useEffect(() => { setRules(policy.rules); setName(policy.name); setVersion(policy.version_label); setRef(policy.source_reference ?? ""); }, [policy]);

  const refresh = () => { qc.invalidateQueries({ queryKey: ["policies"] }); qc.invalidateQueries({ queryKey: ["ws"] }); };
  const save = useMutation({ mutationFn: () => patch(`/api/policies/${policy.id}`, { name, version_label: version, source_reference: ref, rules }), onSuccess: refresh });
  const activate = useMutation({ mutationFn: () => post(`/api/policies/${policy.id}/activate`, { confirmation: confirm }), onSuccess: refresh });
  const clone = useMutation({ mutationFn: () => post(`/api/policies/${policy.id}/clone`), onSuccess: refresh });

  const draft = policy.status === "draft";
  const canEdit = draft && hasRole(me, "analyst", "reviewer");
  const ownDraft = policy.created_by_id === me?.id;

  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-2">{policy.name} <StatusBadge status={policy.status} /></span>}
        description={<>{policy.version_label} · drafted by {policy.created_by} {formatDateTime(policy.created_at)}{policy.verified_by && <> · verified by {policy.verified_by} {formatDateTime(policy.verified_at)}</>}</>}
        action={hasRole(me, "analyst", "reviewer") && <Button variant="outline" size="sm" onClick={() => clone.mutate()} loading={clone.isPending}><Copy className="size-4" /> New version from this</Button>}
      />
      <div className="space-y-4 p-6">
        {draft && <Notice tone="amber">Draft. Check every threshold and clause against the policy document, then a different reviewer verifies and activates it.</Notice>}
        {canEdit && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div><Label>Name</Label><Input value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div><Label>Version</Label><Input value={version} onChange={(e) => setVersion(e.target.value)} /></div>
            <div className="sm:col-span-2"><Label>Source reference</Label><Textarea value={ref} onChange={(e) => setRef(e.target.value)} className="min-h-16" /></div>
          </div>
        )}
        {!canEdit && policy.source_reference && <div className="text-sm text-slate-600">{policy.source_reference}</div>}
        <div className="space-y-3">
          {rules.map((r, i) => (
            <RuleEditor key={r.id} rule={r} meta={meta} readOnly={!canEdit} onChange={(nr) => setRules(rules.map((x, j) => (j === i ? nr : x)))} />
          ))}
        </div>
        <ErrorBox error={save.error ?? activate.error ?? clone.error} />
        {canEdit && <Button onClick={() => save.mutate()} loading={save.isPending}>Save draft</Button>}
        {draft && hasRole(me, "reviewer") && (
          <div className="rounded-xl border border-au-purple/30 bg-au-purple-light/40 p-4">
            <div className="font-semibold">Verify and activate</div>
            {ownDraft ? (
              <div className="mt-1 text-sm text-slate-600">You edited this draft last, so another reviewer must verify it (maker-checker).</div>
            ) : (
              <form className="mt-2 space-y-2" onSubmit={(e) => { e.preventDefault(); activate.mutate(); }}>
                <Textarea value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder="Confirmation, e.g. thresholds and clauses checked against policy extract pages 3-7" required minLength={3} />
                <Button type="submit" variant="success" loading={activate.isPending}><ShieldCheck className="size-4" /> Verify & activate</Button>
                <div className="text-xs text-slate-500">All appraisals are re-checked against the new version.</div>
              </form>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

export function PoliciesPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [selected, setSelected] = useState<string | null>(null);
  const [docId, setDocId] = useState("");
  const { data, error } = useQuery({ queryKey: ["policies"], queryFn: () => api<PoliciesResponse>("/api/policies") });
  const { data: docs } = useQuery({ queryKey: ["policy-docs"], queryFn: () => api<PolicyDoc[]>("/api/policy-documents") });
  const { data: sys } = useQuery({ queryKey: ["system"], queryFn: () => api<SystemStatus>("/api/system") });
  const onNew = (p: Policy) => { setSelected(p.id); qc.invalidateQueries({ queryKey: ["policies"] }); };
  const fromTemplate = useMutation({ mutationFn: () => post<Policy>("/api/policies/template"), onSuccess: onNew });
  const propose = useMutation({ mutationFn: () => post<Policy>("/api/policies/propose", { document_id: docId }), onSuccess: onNew });

  const current = data?.policies.find((p) => p.id === selected) ?? data?.policies.find((p) => p.status === "active") ?? data?.policies[0];
  const canDraft = hasRole(me, "analyst", "reviewer");

  return (
    <div>
      <PageTitle
        title="Investment Policies"
        subtitle="Edit a draft, then a different reviewer verifies and activates it."
        action={canDraft && <Button onClick={() => fromTemplate.mutate()} loading={fromTemplate.isPending}><FilePlus2 className="size-4" /> Draft from 7 mandatory checks</Button>}
      />
      <ErrorBox error={error ?? fromTemplate.error ?? propose.error} />

      {canDraft && (
        <Card className="mb-6 p-5">
          <div className="flex flex-wrap items-end gap-3">
            
            <div className="min-w-64 flex-1">
              <Label hint="(upload it as 'Investment Policy extract' in any appraisal)">Draft rules from a policy document with AI</Label>
              <Select value={docId} onChange={(e) => setDocId(e.target.value)}>
                <option value="">Choose a parsed policy document</option>
                {docs?.map((d) => <option key={d.id} value={d.id} disabled={!d.ai_allowed}>{d.file_name} · {d.confidentiality}{!d.ai_allowed ? " (not cleared for AI)" : ""}</option>)}
              </Select>
            </div>
            <Button variant="outline" onClick={() => propose.mutate()} loading={propose.isPending} disabled={!docId || !sys?.llm_enabled}>Propose rules</Button>
          </div>
          {!sys?.llm_enabled && <div className="mt-2 text-sm text-slate-500">Needs OpenRouter keys in backend/.env.</div>}
        </Card>
      )}

      {data?.policies.length === 0 && <Card><Empty>No policy yet. Start from the 7 mandatory checks.</Empty></Card>}
      {data && current && (
        <div className="grid gap-6 xl:grid-cols-[18rem_1fr]">
          <Card className="h-fit">
            <CardHeader title="Versions" />
            <ul className="divide-y divide-slate-100">
              {data.policies.map((p) => (
                <li key={p.id}>
                  <button onClick={() => setSelected(p.id)} className={cn("w-full px-5 py-3 text-left hover:bg-slate-50", current.id === p.id && "bg-au-purple-light/60")}>
                    <div className="flex items-center justify-between gap-2"><span className="truncate font-medium">{p.version_label}</span><StatusBadge status={p.status} /></div>
                    <div className="truncate text-xs text-slate-500">{p.name}</div>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <PolicyDetail key={current.id} policy={current} meta={data} />
        </div>
      )}
    </div>
  );
}
