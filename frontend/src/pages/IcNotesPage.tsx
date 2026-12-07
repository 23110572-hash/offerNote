import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileDown, FileText, Pencil, RotateCcw, Send, Undo2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { Comments } from "@/components/Comments";
import { wsKey } from "@/components/WorkspaceShell";
import { Badge, Button, Card, CardHeader, Empty, ErrorBox, Input, Label, Notice, PageTitle, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, post, type Note, type NoteSection, type NoteSummary, type Report, type SystemStatus } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, download, formatDateTime } from "@/lib/utils";
import { ReportList } from "@/pages/IpoWorkingPage";

const NARR = {
  template: { label: "[T] System template", tone: "slate" },
  ai: { label: "[AI] AI-generated · review required", tone: "orange" },
  human: { label: "[H] Edited by analyst", tone: "purple" },
} as const;
const DECISIONS = ["Apply", "Apply with conditions", "Do not apply", "Defer"];

function SectionView({ s, editing, text, onText, workspaceId }: { s: NoteSection; editing: boolean; text: string; onText: (v: string) => void; workspaceId: string }) {
  const [showComments, setShowComments] = useState(false);
  const facts = s.facts.filter((f) => !f.items?.length);
  const lists = s.facts.filter((f) => f.items?.length);
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-slate-50 px-6 py-3">
        <h3 className="text-lg font-semibold text-au-purple">{s.title}</h3>
        <div className="flex items-center gap-2">
          {s.key !== "recommendation" && <Badge tone={NARR[s.narrative_source].tone}>{NARR[s.narrative_source].label}</Badge>}
          {s.reviewer_status === "reviewed" && <Badge tone="green">Reviewed</Badge>}
        </div>
      </div>
      <div className="space-y-4 p-6">
        {s.key !== "recommendation" && (editing ? (
          <Textarea value={text} onChange={(e) => onText(e.target.value)} className="min-h-32" />
        ) : (
          <p className="leading-relaxed whitespace-pre-wrap">{s.narrative}</p>
        ))}
        {s.unsupported_numbers.length > 0 && (
          <Notice tone="red" icon={<AlertTriangle className="size-4" />}>
            Numbers not found in the cited facts: <b>{s.unsupported_numbers.join(", ")}</b>. Check them before approval.
          </Notice>
        )}
        {facts.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold text-slate-500 uppercase">
                <tr><th className="px-4 py-2">[E] Extracted fact</th><th className="px-4 py-2 text-right">Value</th><th className="px-4 py-2">Source</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {facts.map((f, i) => (
                  <tr key={i} className={cn(!f.available && "text-slate-400")}>
                    <td className="px-4 py-2">{f.label}</td>
                    <td className="px-4 py-2 text-right font-medium tabular-nums">{f.value}</td>
                    <td className="px-4 py-2 text-xs">{f.source ?? <span className="text-amber-700">Not available</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {lists.map((f, i) => (
          <div key={i}>
            <div className="text-sm font-semibold">[E] {f.label} <span className="font-normal text-slate-500">· {f.source}</span></div>
            <ul className="mt-1 list-disc space-y-1 pl-6 text-sm">{f.items!.map((it, j) => <li key={j}>{it}</li>)}</ul>
          </div>
        ))}
        {s.calculations.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold text-slate-500 uppercase">
                <tr><th className="px-4 py-2">[C] {s.key === "compliance_status" ? "Check" : "Calculation"}</th><th className="px-4 py-2 text-right">Value</th><th className="px-4 py-2">{s.key === "compliance_status" ? "Status" : "Formula"}</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {s.calculations.map((c, i) => (
                  <tr key={i}>
                    <td className="px-4 py-2">{c.label}{c.clause && <div className="text-xs text-slate-500">{c.clause} · {c.threshold}</div>}</td>
                    <td className="px-4 py-2 text-right font-medium tabular-nums">{c.value}</td>
                    <td className="px-4 py-2 text-xs text-slate-600">{c.kind === "compliance" ? <StatusBadge status={c.status} /> : c.formula}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <button onClick={() => setShowComments(!showComments)} className="text-sm font-medium text-au-purple hover:underline">
          {showComments ? "Hide comments" : "Comments"}
        </button>
        {showComments && <Comments workspaceId={workspaceId} entityType="section" entityId={s.key} />}
      </div>
    </Card>
  );
}

function NoteEditor({ note, workspaceId }: { note: Note; workspaceId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isMaker = hasRole(me, "analyst", "reviewer");
  const isChecker = hasRole(me, "reviewer");
  const [editing, setEditing] = useState(false);
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [rec, setRec] = useState<Record<string, string>>(note.recommendation ?? {});
  const [reason, setReason] = useState("");
  const [decisionNote, setDecisionNote] = useState("");
  useEffect(() => {
    setTexts(Object.fromEntries(note.sections.map((s) => [s.key, s.narrative])));
    setRec(note.recommendation ?? {});
  }, [note]);

  const refresh = () => qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
  const revise = useMutation({
    mutationFn: () => {
      const changed = Object.fromEntries(Object.entries(texts).filter(([k, v]) => v !== note.sections.find((s) => s.key === k)?.narrative));
      return post<Note>(`/api/ic-notes/${note.id}/revise`, { narratives: changed, recommendation: rec, reason });
    },
    onSuccess: () => { setEditing(false); setReason(""); refresh(); },
  });
  const action = useMutation({
    mutationFn: (kind: "submit" | "return" | "approve") => post<Note>(`/api/ic-notes/${note.id}/${kind}`, kind === "submit" ? undefined : { note: decisionNote }),
    onSuccess: () => { setDecisionNote(""); refresh(); },
  });
  const exp = useMutation({
    mutationFn: (fmt: "docx" | "pdf") => post<Report>(`/api/ic-notes/${note.id}/export/${fmt}`),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: wsKey(workspaceId, "reports") }); download(`/api/reports/${r.id}/download`); },
  });

  const open = note.status === "draft" || note.status === "in_review";
  const ownVersion = note.created_by_id === me?.id;

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xl font-semibold">IC note v{note.version}</span>
              <StatusBadge status={note.status} />
              {note.stale && <Badge tone="amber">Data changed since generation</Badge>}
            </div>
            <div className="mt-1 text-sm text-slate-500">
              By {note.created_by} · {formatDateTime(note.created_at)}{note.change_reason && ` · ${note.change_reason}`}
              {note.approved_by && <> · approved by {note.approved_by} on {formatDateTime(note.approved_at)}</>}
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => exp.mutate("docx")} loading={exp.isPending && exp.variables === "docx"}><FileDown className="size-4" /> Word</Button>
            <Button variant="outline" onClick={() => exp.mutate("pdf")} loading={exp.isPending && exp.variables === "pdf"}><FileDown className="size-4" /> PDF</Button>
            {isMaker && open && !editing && <Button variant="outline" onClick={() => setEditing(true)}><Pencil className="size-4" /> Edit</Button>}
            {isMaker && note.status === "draft" && !editing && <Button onClick={() => action.mutate("submit")} loading={action.isPending && action.variables === "submit"}><Send className="size-4" /> Submit for review</Button>}
          </div>
        </div>
        {note.stale && open && <div className="mt-3"><Notice tone="amber">Facts, calculations or policy results changed after this version was generated. Generate a new version before approval.</Notice></div>}
        <div className="mt-3"><ErrorBox error={action.error ?? exp.error} /></div>
      </Card>

      {note.status === "in_review" && isChecker && (
        <Card className="border-au-purple/30 p-5">
          <div className="font-semibold">Reviewer decision</div>
          <div className="mt-1 text-sm text-slate-500">
            {ownVersion ? "You prepared this version, so another reviewer must approve it (maker-checker)." : `Open critical exceptions: ${note.open_critical_exceptions ?? 0}.`}
          </div>
          <Textarea className="mt-3" value={decisionNote} onChange={(e) => setDecisionNote(e.target.value)} placeholder="Approval or return note" />
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="success" onClick={() => action.mutate("approve")} loading={action.isPending && action.variables === "approve"} disabled={ownVersion}>
              <CheckCircle2 className="size-4" /> Approve
            </Button>
            <Button variant="outline" onClick={() => action.mutate("return")} loading={action.isPending && action.variables === "return"}>
              <Undo2 className="size-4" /> Return to draft
            </Button>
          </div>
        </Card>
      )}

      {note.sections.map((s) => (
        <div key={s.key}>
          <SectionView s={s} editing={editing} text={texts[s.key] ?? ""} onText={(v) => setTexts({ ...texts, [s.key]: v })} workspaceId={workspaceId} />
          {s.key === "recommendation" && (
            <Card className="mt-3 p-6">
              <div className="mb-3 text-sm text-slate-500">Completed by a person. The system never recommends or decides.</div>
              {editing ? (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <Label htmlFor="rd">Recommendation</Label>
                    <Select id="rd" value={rec.decision ?? ""} onChange={(e) => setRec({ ...rec, decision: e.target.value })}>
                      <option value="">Not decided</option>
                      {DECISIONS.map((d) => <option key={d}>{d}</option>)}
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="ra">Proposed amount (₹ crore)</Label>
                    <Input id="ra" value={rec.amount_cr ?? ""} onChange={(e) => setRec({ ...rec, amount_cr: e.target.value })} />
                  </div>
                  <div className="sm:col-span-2">
                    <Label htmlFor="rc">Conditions</Label>
                    <Textarea id="rc" value={rec.conditions ?? ""} onChange={(e) => setRec({ ...rec, conditions: e.target.value })} />
                  </div>
                  <div className="sm:col-span-2">
                    <Label htmlFor="rr">Rationale</Label>
                    <Textarea id="rr" value={rec.rationale ?? ""} onChange={(e) => setRec({ ...rec, rationale: e.target.value })} />
                  </div>
                </div>
              ) : (
                <dl className="grid grid-cols-[10rem_1fr] gap-x-4 gap-y-2 text-sm">
                  {[["Recommendation", "decision"], ["Amount (₹ cr)", "amount_cr"], ["Conditions", "conditions"], ["Rationale", "rationale"], ["Recorded by", "recorded_by"]].map(([l, k]) => (
                    <div key={k} className="contents">
                      <dt className="text-slate-500">{l}</dt>
                      <dd className={cn(!note.recommendation?.[k] && "text-slate-400 italic")}>{note.recommendation?.[k] || "To be completed by the reviewer"}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </Card>
          )}
        </div>
      ))}

      {editing && (
        <Card className="sticky bottom-4 border-au-purple/30 p-5 shadow-xl">
          <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); revise.mutate(); }}>
            <div className="min-w-64 flex-1">
              <Label htmlFor="rev">Reason for changes</Label>
              <Input id="rev" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />
            </div>
            <Button type="submit" loading={revise.isPending}>Save as v{note.version + 1}</Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
            <div className="w-full"><ErrorBox error={revise.error} /></div>
          </form>
        </Card>
      )}
    </div>
  );
}

export function IcNotesPage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canEdit = hasRole(me, "analyst", "reviewer");
  const [selected, setSelected] = useState<string | null>(null);
  const { data: sys } = useQuery({ queryKey: ["system"], queryFn: () => api<SystemStatus>("/api/system") });
  const { data: notes, error } = useQuery({
    queryKey: wsKey(workspaceId, "notes"),
    queryFn: () => api<NoteSummary[]>(`/api/workspaces/${workspaceId}/ic-notes`),
  });
  const current = selected ?? notes?.[0]?.id ?? null;
  const { data: note } = useQuery({
    queryKey: wsKey(workspaceId, "note", current),
    queryFn: () => api<Note>(`/api/ic-notes/${current}`),
    enabled: !!current,
  });
  const gen = useMutation({
    mutationFn: (useAi: boolean) => post<Note>(`/api/workspaces/${workspaceId}/ic-notes/generate`, { use_ai: useAi }),
    onSuccess: (n) => { setSelected(n.id); qc.invalidateQueries({ queryKey: ["ws", workspaceId] }); },
  });

  return (
    <div>
      <PageTitle
        title="IC Notes"
        subtitle="Generate a draft, edit it, then submit it for review."
        action={canEdit && (
          <>
            <Button variant="outline" onClick={() => gen.mutate(true)} loading={gen.isPending && gen.variables === true} disabled={!sys?.llm_enabled}
                    title={sys?.llm_enabled ? "" : "Add OpenRouter keys to enable"}>
              Generate with AI text
            </Button>
            <Button onClick={() => gen.mutate(false)} loading={gen.isPending && gen.variables === false}>
              {notes?.length ? <RotateCcw className="size-4" /> : <FileText className="size-4" />} {notes?.length ? "Regenerate" : "Generate draft"}
            </Button>
          </>
        )}
      />
      <ErrorBox error={error ?? gen.error} />

      {notes?.length === 0 && (
        <Card><Empty>No IC note yet. Generate a draft from the current verified data.</Empty></Card>
      )}

      {!!notes?.length && (
        <div className="grid gap-6 xl:grid-cols-[16rem_1fr]">
          <div className="space-y-4">
            <Card>
              <CardHeader title="Versions" />
              <ul className="divide-y divide-slate-100">
                {notes.map((n) => (
                  <li key={n.id}>
                    <button onClick={() => setSelected(n.id)} className={cn("w-full px-5 py-3 text-left hover:bg-slate-50", current === n.id && "bg-au-purple-light/60")}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold">v{n.version}</span>
                        <StatusBadge status={n.status} />
                      </div>
                      <div className="mt-0.5 text-xs text-slate-500">{formatDateTime(n.created_at)}</div>
                      <div className="truncate text-xs text-slate-500">{n.created_by}</div>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <CardHeader title="Exported files" />
              <ReportList workspaceId={workspaceId} kinds={["ic_note_docx", "ic_note_pdf"]} />
            </Card>
          </div>
          <div>{note ? <NoteEditor key={note.id} note={note} workspaceId={workspaceId} /> : <Empty>Loading…</Empty>}</div>
        </div>
      )}
    </div>
  );
}
