import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Download, FilePlus2, FileText, Pencil, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Dropzone, uploadFiles } from "@/components/Dropzone";
import { useDocuments, useProcessing, useWorkspace, wsKey } from "@/components/WorkspaceShell";
import { Button, Card, CardHeader, ErrorBox, Input, Label, Notice, Select, Stat, StatusBadge } from "@/components/ui";
import { api, patch, post, type Note, type Overview, type Report, type Workspace } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, download, formatDateTime } from "@/lib/utils";

const CONCLUSION_TONE = {
  pass: "text-emerald-600",
  conditional: "text-sky-600",
  manual_review: "text-amber-600",
  breach: "text-red-600",
  blocked: "text-red-600",
};

export function OverviewPage() {
  const { workspaceId = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canEdit = hasRole(me, "analyst", "reviewer");
  const { data: ws } = useWorkspace(workspaceId);
  const { data: docs } = useDocuments(workspaceId);
  const { current } = useProcessing();
  const { data: ov, error } = useQuery({
    queryKey: wsKey(workspaceId, "overview"),
    queryFn: () => api<Overview>(`/api/workspaces/${workspaceId}/overview`),
  });

  const [files, setFiles] = useState<File[]>([]);
  const upload = useMutation({
    mutationFn: async () => {
      const result = await uploadFiles(workspaceId, files);
      setFiles([]);
      qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
      if (result.errors.length) throw new Error(result.errors.join("; "));
      return result;
    },
  });

  const generateNote = useMutation({
    mutationFn: () => post<Note>(`/api/workspaces/${workspaceId}/ic-notes/generate`, { use_ai: false }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
      navigate(`/ipo/${workspaceId}/ic-notes`);
    },
  });
  const report = useMutation({
    mutationFn: (kind: string) => post<Report>(`/api/workspaces/${workspaceId}/reports/${kind}`),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: wsKey(workspaceId, "reports") });
      download(`/api/reports/${r.id}/download`);
    },
  });

  const parsed = docs?.filter((d) => d.status === "parsed").length ?? 0;
  const hasRhp = docs?.some((d) => d.doc_type === "rhp") ?? false;
  const crit = ov?.exceptions.critical ?? 0;
  const openExc = ov ? ov.exceptions.critical + ov.exceptions.major + ov.exceptions.minor : 0;

  const steps = [
    { label: "Documents uploaded & parsed", done: !!docs?.length && parsed === docs.length && !current, to: "documents",
      hint: docs?.length ? `${parsed} of ${docs.length} parsed` : "Drop the RHP and other documents" },
    { label: "Data extracted with page citations", done: (ov?.selected ?? 0) > 0, to: "extracted",
      hint: ov ? `${ov.selected} values selected · ${ov.needs_review} need review` : "" },
    { label: "Critical exceptions resolved", done: !!ov && ov.facts > 0 && crit === 0, to: "exceptions", hint: `${crit} critical open` },
    { label: "Investment Policy checks complete", done: ov?.conclusion === "pass" || ov?.conclusion === "conditional", to: "compliance",
      hint: ov?.conclusion_text ?? "" },
    { label: "IC note drafted", done: !!ov?.latest_note, to: "ic-notes",
      hint: ov?.latest_note ? `v${ov.latest_note.version} · ${ov.latest_note.status.replace("_", " ")}${ov.latest_note.stale ? " · data changed" : ""}` : "Not generated yet" },
    { label: "Approved by reviewer", done: ov?.latest_note?.status === "approved", to: "ic-notes", hint: "Maker-checker approval" },
  ];
  const doneCount = steps.filter((s) => s.done).length;

  return (
    <div className="space-y-6">
      <ErrorBox error={error} />
      {docs && docs.length === 0 && (
        <Notice tone="purple" icon={<FilePlus2 className="size-5" />}>
          <div className="font-semibold">Start by adding the Red Herring Prospectus.</div>
          Also add the anchor allocation file, NSE/BSE issue information, rating rationale and price-band advertisement if you have them.
        </Notice>
      )}
      {docs && docs.length > 0 && !hasRhp && (
        <Notice tone="amber">No document is classified as the RHP. If one is, change its type on the IPO Documents page.</Notice>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Policy conclusion" value={<span className={cn(ov && CONCLUSION_TONE[ov.conclusion])}>{ov ? ov.conclusion.replace("_", " ") : "—"}</span>}
              hint={ov?.conclusion_text} onClick={() => navigate("compliance")} />
        <Stat label="Open exceptions" value={openExc} tone={crit ? "text-red-600" : undefined}
              hint={ov ? `${ov.exceptions.critical} critical · ${ov.exceptions.major} major · ${ov.exceptions.minor} minor` : ""}
              onClick={() => navigate("exceptions")} />
        <Stat label="Extracted values" value={ov?.selected ?? 0} hint={ov ? `${ov.validated} validated · ${ov.needs_review} to review` : ""}
              onClick={() => navigate("extracted")} />
        <Stat label="IC note" value={ov?.latest_note ? `v${ov.latest_note.version}` : "—"}
              hint={ov?.latest_note ? <StatusBadge status={ov.latest_note.status} /> : "Not generated"} onClick={() => navigate("ic-notes")} />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.3fr_1fr]">
        <Card>
          <CardHeader title="Appraisal progress" description={`${doneCount} of ${steps.length} steps complete`} />
          <ol className="divide-y divide-slate-100">
            {steps.map((s, i) => (
              <li key={s.label}>
                <button onClick={() => navigate(s.to)} className="flex w-full items-center gap-4 px-6 py-3.5 text-left transition hover:bg-slate-50">
                  {s.done ? <CheckCircle2 className="size-6 shrink-0 text-emerald-500" /> : <Circle className="size-6 shrink-0 text-slate-300" />}
                  <div className="min-w-0 flex-1">
                    <div className={cn("font-medium", s.done ? "text-slate-900" : "text-slate-700")}>
                      {i + 1}. {s.label}
                    </div>
                    {s.hint && <div className="truncate text-sm text-slate-500">{s.hint}</div>}
                  </div>
                </button>
              </li>
            ))}
          </ol>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader title="Quick actions" />
            <div className="grid gap-3 p-6">
              {canEdit && (
                <Button size="lg" onClick={() => generateNote.mutate()} loading={generateNote.isPending}>
                  <FileText className="size-5" /> Generate IC note draft
                </Button>
              )}
              {me?.role !== "viewer" && (
                <>
                  <Button size="lg" variant="outline" onClick={() => report.mutate("ipo_working")} loading={report.isPending && report.variables === "ipo_working"}>
                    <Download className="size-5" /> Download IPO Working (Excel)
                  </Button>
                  <Button size="lg" variant="outline" onClick={() => report.mutate("exception_report")} loading={report.isPending && report.variables === "exception_report"}>
                    <Download className="size-5" /> Download Exception Report
                  </Button>
                </>
              )}
              <Button size="lg" variant="ghost" onClick={() => navigate("compliance")}>
                <ShieldCheck className="size-5" /> View policy checks
              </Button>
              <ErrorBox error={generateNote.error ?? report.error} />
              {ov?.analysed_at && <div className="text-xs text-slate-400">Last analysed {formatDateTime(ov.analysed_at)}</div>}
            </div>
          </Card>
          {ws && <DetailsCard ws={ws} canEdit={canEdit} />}
        </div>
      </div>

      {canEdit && (
        <Card>
          <CardHeader title="Add documents" />
          <div className="space-y-3 p-6">
            <Dropzone files={files} onChange={setFiles} compact disabled={upload.isPending} />
            {files.length > 0 && (
              <Button variant="accent" onClick={() => upload.mutate()} loading={upload.isPending}>
                Upload {files.length} file{files.length > 1 ? "s" : ""}
              </Button>
            )}
            <ErrorBox error={upload.error} />
          </div>
        </Card>
      )}
    </div>
  );
}

function DetailsCard({ ws, canEdit }: { ws: Workspace; canEdit: boolean }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ name: ws.name, issuer_name: ws.issuer_name, issue_type: ws.issue_type });
  const save = useMutation({
    mutationFn: () => patch<Workspace>(`/api/workspaces/${ws.id}`, form),
    onSuccess: () => {
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["ws", ws.id] });
      qc.invalidateQueries({ queryKey: ["workspaces"] });
    },
  });

  return (
    <Card>
      <CardHeader
        title="Issue details"
        description={ws.details_source === "auto" ? "Read from the RHP. Edit if wrong." : undefined}
        action={canEdit && !editing && (
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
            <Pencil className="size-4" /> Edit
          </Button>
        )}
      />
      {editing ? (
        <form className="space-y-4 p-6" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <div>
            <Label htmlFor="d-name">IPO name</Label>
            <Input id="d-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          </div>
          <div>
            <Label htmlFor="d-issuer">Issuer</Label>
            <Input id="d-issuer" value={form.issuer_name} onChange={(e) => setForm({ ...form, issuer_name: e.target.value })} required />
          </div>
          <div>
            <Label htmlFor="d-type">Issue type</Label>
            <Select id="d-type" value={form.issue_type} onChange={(e) => setForm({ ...form, issue_type: e.target.value as Workspace["issue_type"] })}>
              <option value="mainboard">Mainboard</option>
              <option value="sme">SME</option>
            </Select>
          </div>
          <ErrorBox error={save.error} />
          <div className="flex gap-2">
            <Button type="submit" loading={save.isPending}>Save</Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2.5 p-6 text-sm">
          <dt className="text-slate-500">Issuer</dt>
          <dd className="font-medium">{ws.issuer_name}</dd>
          <dt className="text-slate-500">Issue type</dt>
          <dd className="font-medium">{ws.issue_type === "sme" ? "SME" : "Mainboard"}</dd>
          <dt className="text-slate-500">Documents</dt>
          <dd className="font-medium">{ws.document_count}</dd>
          <dt className="text-slate-500">Created</dt>
          <dd>{formatDateTime(ws.created_at)}</dd>
        </dl>
      )}
    </Card>
  );
}
