import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, History, Pencil, Plus, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useParams } from "react-router";
import { Comments } from "@/components/Comments";
import { useDocuments, wsKey } from "@/components/WorkspaceShell";
import { Badge, Button, Card, Drawer, Empty, ErrorBox, Input, Label, Notice, PageTitle, Select, StatusBadge, Tabs, Textarea } from "@/components/ui";
import { api, post, type Fact, type FactsResponse, type FieldDictionary } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, formatDateTime } from "@/lib/utils";

const METHOD_LABEL: Record<Fact["method"], string> = { table: "Table", text_rule: "Text rule", llm: "AI (verified quote)", manual: "Manual" };

export function useFacts(workspaceId: string) {
  return useQuery({ queryKey: wsKey(workspaceId, "facts"), queryFn: () => api<FactsResponse>(`/api/workspaces/${workspaceId}/facts`) });
}

export function useFields() {
  return useQuery({ queryKey: ["fields"], queryFn: () => api<FieldDictionary>("/api/fields"), staleTime: Infinity });
}

function Confidence({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  return (
    <span className={cn("tabular-nums text-sm font-medium", pct >= 80 ? "text-emerald-700" : pct >= 60 ? "text-amber-700" : "text-red-700")}>{pct}%</span>
  );
}

export function FactDrawer({ fact, workspaceId, onClose }: { fact: Fact | null; workspaceId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isChecker = hasRole(me, "reviewer");
  const [mode, setMode] = useState<"view" | "correct" | "reject">("view");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [page, setPage] = useState("");
  const history = useQuery({
    queryKey: ["fact-history", fact?.id],
    queryFn: () => api<Fact[]>(`/api/facts/${fact!.id}/history`),
    enabled: !!fact,
  });

  const done = () => {
    qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
    setMode("view");
    setReason("");
    onClose();
  };
  const act = useMutation({
    mutationFn: (kind: "validate" | "correct" | "reject") =>
      post(`/api/facts/${fact!.id}/${kind}`, kind === "correct" ? { value, reason, page_number: page ? Number(page) : undefined } : { reason }),
    onSuccess: done,
  });

  if (!fact) return null;
  const editable = fact.is_current && fact.status !== "rejected" && !fact.masked;

  return (
    <Drawer open onClose={onClose} title={<span>{fact.label}{fact.period_label && <span className="text-slate-500"> · {fact.period_label}</span>}</span>}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={fact.status} />
          {fact.selected && <Badge tone="purple">Used in calculations</Badge>}
          <Badge>{METHOD_LABEL[fact.method]}</Badge>
          <span className="text-sm text-slate-500">Confidence <Confidence value={fact.confidence} /></span>
          <span className="text-sm text-slate-500">v{fact.version}</span>
        </div>

        <div className="grid gap-4 rounded-xl bg-slate-50 p-4 sm:grid-cols-2">
          <div>
            <div className="text-xs font-semibold text-slate-500 uppercase">Normalised value</div>
            <div className="mt-1 text-2xl font-semibold">{fact.display}</div>
            {fact.items.length > 0 && (
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{fact.items.map((it, i) => <li key={i}>{it}</li>)}</ul>
            )}
          </div>
          <div>
            <div className="text-xs font-semibold text-slate-500 uppercase">As printed</div>
            <div className="mt-1 font-mono text-lg">{fact.raw_value || "—"}</div>
            <div className="text-sm text-slate-500">{fact.raw_unit ?? "unit not stated"} · basis {fact.basis.replaceAll("_", " ")}</div>
          </div>
          <div className="sm:col-span-2">
            <div className="text-xs font-semibold text-slate-500 uppercase">Source</div>
            <div className="mt-1 font-medium">
              {fact.document_name ? `${fact.document_name}, page ${fact.page_number ?? "—"}` : "Analyst input"}
            </div>
            {fact.excerpt && <div className="mt-1 rounded-lg bg-white p-2 text-sm text-slate-600">“{fact.excerpt}”</div>}
            {fact.reason && <div className="mt-2 text-sm"><span className="text-slate-500">Reason: </span>{fact.reason}</div>}
          </div>
        </div>

        {fact.document_id && fact.page_number && (
          <div>
            <div className="mb-2 text-xs font-semibold text-slate-500 uppercase">Original page {fact.page_number}</div>
            <img src={`/api/documents/${fact.document_id}/pages/${fact.page_number}/image`} alt="Source page" className="w-full rounded-lg border border-slate-200" />
          </div>
        )}

        {isChecker && editable && mode === "view" && (
          <div className="flex flex-wrap gap-2">
            {(fact.status === "extracted" || fact.status === "needs_review") && (
              <Button variant="success" onClick={() => act.mutate("validate")} loading={act.isPending && act.variables === "validate"}>
                <Check className="size-4" /> Confirm value
              </Button>
            )}
            <Button variant="outline" onClick={() => { setValue(fact.value == null || typeof fact.value === "object" ? "" : String(fact.value)); setPage(String(fact.page_number ?? "")); setMode("correct"); }}>
              <Pencil className="size-4" /> Correct
            </Button>
            <Button variant="ghost" onClick={() => setMode("reject")}>
              <X className="size-4" /> Reject
            </Button>
          </div>
        )}
        {!isChecker && editable && <Notice tone="blue">Only reviewers can confirm, correct or reject values.</Notice>}

        {mode !== "view" && (
          <form className="space-y-3 rounded-xl border border-slate-200 p-4" onSubmit={(e) => { e.preventDefault(); act.mutate(mode === "correct" ? "correct" : "reject"); }}>
            {mode === "correct" && (
              <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
                <div>
                  <Label htmlFor="cv" hint={`(${fact.unit_label})`}>Correct value</Label>
                  {fact.unit === "json" || fact.unit === "text" ? (
                    <Textarea id="cv" value={value} onChange={(e) => setValue(e.target.value)} required placeholder={fact.unit === "json" ? "One item per line" : ""} />
                  ) : (
                    <Input id="cv" value={value} onChange={(e) => setValue(e.target.value)} required />
                  )}
                </div>
                <div>
                  <Label htmlFor="cp">Page</Label>
                  <Input id="cp" type="number" min={1} value={page} onChange={(e) => setPage(e.target.value)} />
                </div>
              </div>
            )}
            <div>
              <Label htmlFor="cr">Reason (recorded in the audit trail)</Label>
              <Textarea id="cr" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />
            </div>
            <ErrorBox error={act.error} />
            <div className="flex gap-2">
              <Button type="submit" variant={mode === "reject" ? "danger" : "primary"} loading={act.isPending}>
                {mode === "correct" ? "Save new version" : "Reject value"}
              </Button>
              <Button type="button" variant="ghost" onClick={() => setMode("view")}>Cancel</Button>
            </div>
            {mode === "correct" && <div className="text-xs text-slate-500">The original value is kept as version {fact.version}. Dependent calculations, policy checks and notes update automatically.</div>}
          </form>
        )}
        <ErrorBox error={mode === "view" ? act.error : null} />

        {(history.data?.length ?? 0) > 1 && (
          <div>
            <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-700"><History className="size-4" /> Version history</div>
            <ol className="space-y-2">
              {history.data!.map((h) => (
                <li key={h.id} className="flex items-start justify-between gap-3 rounded-lg border border-slate-200 px-3 py-2 text-sm">
                  <div>
                    <div className="font-medium">v{h.version}: {h.display} <span className="font-mono text-slate-500">({h.raw_value})</span></div>
                    <div className="text-xs text-slate-500">{METHOD_LABEL[h.method]} · {formatDateTime(h.created_at)}{h.reason && ` · ${h.reason}`}</div>
                  </div>
                  <StatusBadge status={h.status} />
                </li>
              ))}
            </ol>
          </div>
        )}

        <Comments workspaceId={workspaceId} entityType="fact" entityId={fact.id} />
      </div>
    </Drawer>
  );
}

function AddFactDrawer({ workspaceId, open, onClose, preset }: { workspaceId: string; open: boolean; onClose: () => void; preset?: { field: string; period: string } }) {
  const qc = useQueryClient();
  const { data: dict } = useFields();
  const { data: docs } = useDocuments(workspaceId);
  const [field, setField] = useState(preset?.field ?? "");
  const [period, setPeriod] = useState(preset?.period ?? "");
  const [value, setValue] = useState("");
  const [docId, setDocId] = useState("");
  const [page, setPage] = useState("");
  const [reason, setReason] = useState("");
  const def = dict?.fields.find((f) => f.key === field);
  const internal = def?.category === "internal";
  const add = useMutation({
    mutationFn: () => post(`/api/workspaces/${workspaceId}/facts`, {
      field_key: field, period, value, reason, document_id: docId || undefined, page_number: page ? Number(page) : undefined,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
      setValue(""); setReason(""); setPage("");
      onClose();
    },
  });

  return (
    <Drawer open={open} onClose={onClose} title="Enter a value" width="max-w-xl">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
        <div>
          <Label htmlFor="af">Field</Label>
          <Select id="af" value={field} onChange={(e) => setField(e.target.value)} required>
            <option value="">Choose a field</option>
            {dict && Object.entries(dict.categories).map(([cat, label]) => (
              <optgroup key={cat} label={label}>
                {dict.fields.filter((f) => f.category === cat).map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
              </optgroup>
            ))}
          </Select>
          {def?.help && <div className="mt-1 text-xs text-slate-500">{def.help}</div>}
        </div>
        {def?.periodic && (
          <div>
            <Label htmlFor="ap">Period</Label>
            <Input id="ap" value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="FY2026" required />
          </div>
        )}
        <div>
          <Label htmlFor="av" hint={def ? `(${def.unit_label})` : undefined}>Value</Label>
          {def?.unit === "json" || def?.unit === "text" ? (
            <Textarea id="av" value={value} onChange={(e) => setValue(e.target.value)} required placeholder={def?.unit === "json" ? "One item per line" : ""} />
          ) : (
            <Input id="av" value={value} onChange={(e) => setValue(e.target.value)} required />
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-[1fr_7rem]">
          <div>
            <Label htmlFor="ad" hint={internal ? "(optional for bank inputs)" : "(required)"}>Source document</Label>
            <Select id="ad" value={docId} onChange={(e) => setDocId(e.target.value)} required={!internal}>
              <option value="">{internal ? "Analyst input" : "Choose the source"}</option>
              {docs?.map((d) => <option key={d.id} value={d.id}>{d.file_name}</option>)}
            </Select>
          </div>
          <div>
            <Label htmlFor="apg">Page</Label>
            <Input id="apg" type="number" min={1} value={page} onChange={(e) => setPage(e.target.value)} disabled={!docId} />
          </div>
        </div>
        <div>
          <Label htmlFor="ar">Reason</Label>
          <Textarea id="ar" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />
        </div>
        <ErrorBox error={add.error} />
        <Button type="submit" loading={add.isPending}>Save value</Button>
      </form>
    </Drawer>
  );
}

type View = "selected" | "review" | "all";

export function ExtractedDataPage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canEdit = hasRole(me, "analyst", "reviewer");
  const { data, error, isLoading } = useFacts(workspaceId);
  const { data: dict } = useFields();
  const [view, setView] = useState<View>("selected");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Fact | null>(null);
  const [adding, setAdding] = useState(false);

  const rerun = useMutation({
    mutationFn: () => post(`/api/workspaces/${workspaceId}/extract`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws", workspaceId] }),
  });
  const ai = useMutation({
    mutationFn: (group: string) => post(`/api/workspaces/${workspaceId}/extract/llm/${group}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws", workspaceId] }),
  });

  const conflicts = useMemo(() => new Set(data?.groups.filter((g) => g.conflict).flatMap((g) => g.candidate_ids)), [data]);
  const facts = useMemo(() => {
    const list = (data?.facts ?? []).filter((f) => f.status !== "superseded");
    const filtered = list.filter((f) =>
      view === "selected" ? f.selected || conflicts.has(f.id) : view === "review" ? f.status === "needs_review" || conflicts.has(f.id) : true,
    );
    const s = q.toLowerCase();
    return filtered.filter((f) => !s || `${f.label} ${f.period_label} ${f.document_name ?? ""}`.toLowerCase().includes(s));
  }, [data, view, q, conflicts]);

  const byCat = useMemo(() => {
    const m = new Map<string, Fact[]>();
    for (const f of facts) m.set(f.category, [...(m.get(f.category) ?? []), f]);
    for (const list of m.values()) list.sort((a, b) => a.label.localeCompare(b.label) || b.period.localeCompare(a.period));
    return m;
  }, [facts]);

  const reviewCount = (data?.facts ?? []).filter((f) => f.status === "needs_review").length;

  return (
    <div>
      <PageTitle
        title="Extracted Data"
        subtitle="Click a value to see its source page, then confirm, correct or reject it."
        action={canEdit && (
          <>
            <Button variant="outline" onClick={() => rerun.mutate()} loading={rerun.isPending}>Re-run extraction</Button>
            <Button onClick={() => setAdding(true)}><Plus className="size-4" /> Enter value</Button>
          </>
        )}
      />

      {canEdit && data && (
        <Card className="mb-6 p-5">
          <div className="flex flex-wrap items-center gap-3">
            
            <div className="mr-2 font-semibold">AI extraction</div>
            {data.llm_enabled ? (
              data.llm_groups.map((g) => (
                <Button key={g.key} size="sm" variant="outline" onClick={() => ai.mutate(g.key)} loading={ai.isPending && ai.variables === g.key} disabled={ai.isPending}>
                  {g.label}
                </Button>
              ))
            ) : (
              <span className="text-sm text-slate-500">AI extraction is off. Add the OpenRouter key to backend/.env.</span>
            )}
          </div>
          <div className="mt-2"><ErrorBox error={ai.error ?? rerun.error} /></div>
        </Card>
      )}

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs<View> value={view} onChange={setView} items={[
          { value: "selected", label: "Values in use" },
          { value: "review", label: <>Needs review {reviewCount + conflicts.size > 0 && <Badge tone="amber" className="ml-1">{reviewCount}</Badge>}</> },
          { value: "all", label: "All candidates" },
        ]} />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search fields" className="max-w-xs" />
      </div>

      <ErrorBox error={error} />
      {isLoading && <Empty>Loading…</Empty>}
      {data && facts.length === 0 && <Card><Empty>No values here yet. They appear once documents are processed.</Empty></Card>}

      <div className="space-y-6">
        {dict && [...byCat.entries()].sort(([a], [b]) => Object.keys(dict.categories).indexOf(a) - Object.keys(dict.categories).indexOf(b)).map(([cat, list]) => (
          <Card key={cat} className="overflow-hidden">
            <div className="border-b border-slate-100 bg-slate-50 px-6 py-3 font-semibold">{dict.categories[cat] ?? cat}</div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs font-semibold text-slate-500 uppercase">
                  <tr>
                    <th className="px-6 py-2.5">Field</th>
                    <th className="px-4 py-2.5">Period</th>
                    <th className="px-4 py-2.5 text-right">Value</th>
                    <th className="px-4 py-2.5">Source</th>
                    <th className="px-4 py-2.5">Method</th>
                    <th className="px-4 py-2.5">Confidence</th>
                    <th className="px-4 py-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {list.map((f) => (
                    <tr key={f.id} onClick={() => setOpen(f)} className={cn("cursor-pointer hover:bg-au-purple-light/40", conflicts.has(f.id) && "bg-red-50/60")}>
                      <td className="px-6 py-3 font-medium">{f.label}</td>
                      <td className="px-4 py-3 text-slate-600">{f.period_label || "—"}</td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums">{f.display}</td>
                      <td className="max-w-64 truncate px-4 py-3 text-slate-600">{f.document_name ? `${f.document_name} · p.${f.page_number ?? "—"}` : "Analyst input"}</td>
                      <td className="px-4 py-3 text-slate-600">{METHOD_LABEL[f.method]}</td>
                      <td className="px-4 py-3"><Confidence value={f.confidence} /></td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          <StatusBadge status={f.status} />
                          {conflicts.has(f.id) && <StatusBadge status="conflict" label="Conflict" />}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ))}
      </div>

      <FactDrawer key={open?.id} fact={open} workspaceId={workspaceId} onClose={() => setOpen(null)} />
      <AddFactDrawer workspaceId={workspaceId} open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}
