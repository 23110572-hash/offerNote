import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RotateCcw, ScanText } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";
import { Dropzone, uploadFiles } from "@/components/Dropzone";
import { STAGE_LABEL, useDocuments, useProcessing } from "@/components/WorkspaceShell";
import { Button, Card, CardHeader, Empty, ErrorBox, PageTitle, Progress, Select, StatusBadge } from "@/components/ui";
import {
  api,
  DOCUMENT_TYPES,
  patch,
  type Confidentiality,
  type DocumentRecord,
  type DocumentType,
  type PageDetail,
  type PageSummary,
  type TextSource,
} from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { cn, formatBytes, formatDateTime } from "@/lib/utils";

const SOURCE_STYLE: Record<TextSource, string> = {
  digital: "bg-emerald-100 text-emerald-800",
  ocr: "bg-sky-100 text-sky-800",
  pending_ocr: "bg-amber-100 text-amber-900",
  none: "bg-slate-100 text-slate-500",
};
const SOURCE_LABEL: Record<TextSource, string> = {
  digital: "Digital text",
  ocr: "OCR",
  pending_ocr: "Scanned, OCR pending",
  none: "Blank",
};
const CONF_STYLE: Record<Confidentiality, string> = {
  public: "text-emerald-700",
  internal: "text-amber-700",
  confidential: "text-red-700",
};

export function PageViewer({ doc, initialPage = 1 }: { doc: DocumentRecord; initialPage?: number }) {
  const [page, setPage] = useState(initialPage);
  const { data: pages } = useQuery({
    queryKey: ["doc", doc.id, "pages"],
    queryFn: () => api<PageSummary[]>(`/api/documents/${doc.id}/pages`),
  });
  const { data: detail, error } = useQuery({
    queryKey: ["doc", doc.id, "page", page],
    queryFn: () => api<PageDetail>(`/api/documents/${doc.id}/pages/${page}`),
    enabled: !!pages?.some((p) => p.page_number === page),
  });
  const counts = (pages ?? []).reduce<Record<string, number>>((acc, p) => ({ ...acc, [p.text_source]: (acc[p.text_source] ?? 0) + 1 }), {});

  return (
    <Card className="mt-6">
      <CardHeader
        title={`Evidence viewer · ${doc.file_name}`}
        description={`${pages?.length ?? 0} of ${doc.page_count ?? 0} pages parsed`}
        action={
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(SOURCE_LABEL) as TextSource[]).filter((s) => counts[s]).map((s) => (
              <span key={s} className={cn("rounded-md px-2 py-0.5 text-xs font-medium", SOURCE_STYLE[s])}>
                {SOURCE_LABEL[s]}: {counts[s]}
              </span>
            ))}
          </div>
        }
      />
      {!pages?.length ? (
        <Empty>Pages appear here once the document is processed.</Empty>
      ) : (
        <>
          <div className="flex max-h-32 flex-wrap gap-1 overflow-y-auto border-b border-slate-100 px-6 py-3">
            {pages.map((p) => (
              <button
                key={p.page_number}
                onClick={() => setPage(p.page_number)}
                title={`${SOURCE_LABEL[p.text_source]} · ${p.table_count} tables`}
                className={cn("h-7 min-w-9 rounded-md px-1 text-xs tabular-nums", SOURCE_STYLE[p.text_source], page === p.page_number && "ring-2 ring-au-purple")}
              >
                {p.page_number}
              </button>
            ))}
          </div>
          <div className="grid gap-6 p-6 lg:grid-cols-2">
            <div>
              <div className="mb-2 text-xs font-semibold text-slate-500 uppercase">Original page {page}</div>
              <img
                key={`${doc.id}-${page}`}
                src={`/api/documents/${doc.id}/pages/${page}/image`}
                alt={`Page ${page} of ${doc.file_name}`}
                className="w-full rounded-lg border border-slate-200"
                loading="lazy"
              />
            </div>
            <div className="min-w-0">
              <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-500 uppercase">
                Extracted content
                {detail && <span className={cn("rounded px-1.5 py-0.5 normal-case", SOURCE_STYLE[detail.text_source])}>{SOURCE_LABEL[detail.text_source]}</span>}
                {detail?.ocr_confidence != null && <span className="normal-case">confidence {(detail.ocr_confidence * 100).toFixed(1)}%</span>}
              </div>
              <ErrorBox error={error} />
              {detail?.text_source === "pending_ocr" && (
                <div className="mb-3 flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                  <ScanText className="mt-0.5 size-4 shrink-0" />
                  Scanned page without text yet. OCR is off, or this document's confidentiality level does not allow external OCR.
                </div>
              )}
              {detail?.tables?.map((t, i) => (
                <div key={i} className="mb-4 overflow-x-auto rounded-lg border border-slate-200">
                  <div className="bg-slate-50 px-3 py-1.5 text-xs text-slate-500">Table {i + 1} (raw cell values)</div>
                  <table className="w-full text-sm">
                    <tbody>
                      {t.rows.map((row, r) => (
                        <tr key={r} className={cn("border-t border-slate-100", r === 0 && "bg-slate-50 font-medium")}>
                          {row.map((cell, c) => (
                            <td key={c} className="px-2 py-1 whitespace-pre-wrap tabular-nums">{cell}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
              <pre className="max-h-[36rem] overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm whitespace-pre-wrap">
                {detail?.text || (detail ? "(no text)" : "")}
              </pre>
            </div>
          </div>
        </>
      )}
    </Card>
  );
}

export function DocumentsPage() {
  const { workspaceId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canEdit = hasRole(me, "analyst", "reviewer");
  const { data: docs, isLoading, error } = useDocuments(workspaceId);
  const { current, retry } = useProcessing();
  const [selected, setSelected] = useState<string | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const selectedDoc = docs?.find((d) => d.id === selected);

  const upload = useMutation({
    mutationFn: async () => {
      const result = await uploadFiles(workspaceId, files);
      setFiles([]);
      qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
      if (result.errors.length) throw new Error(result.errors.join("; "));
      return result;
    },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Partial<DocumentRecord> }) => patch<DocumentRecord>(`/api/documents/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws", workspaceId] }),
  });

  return (
    <div>
      <PageTitle title="IPO Documents" subtitle="Add files, and change a file's type or confidentiality if it was detected wrongly." />

      {canEdit && (
        <Card className="mb-6 p-6">
          <Dropzone files={files} onChange={setFiles} compact disabled={upload.isPending} />
          {files.length > 0 && (
            <div className="mt-3">
              <Button variant="accent" onClick={() => upload.mutate()} loading={upload.isPending}>
                Upload {files.length} file{files.length > 1 ? "s" : ""}
              </Button>
            </div>
          )}
          <div className="mt-3">
            <ErrorBox error={upload.error} />
          </div>
        </Card>
      )}

      <ErrorBox error={error ?? update.error} />
      <Card>
        <CardHeader title="Source documents" description="Click a file name to view its pages." />
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold text-slate-500 uppercase">
              <tr>
                <th className="px-6 py-3">Document</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Confidentiality</th>
                <th className="px-4 py-3">Pages</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {docs?.map((d) => {
                const running = current?.documentId === d.id;
                return (
                  <tr key={d.id} className={cn("align-top hover:bg-slate-50", selected === d.id && "bg-au-purple-light/40")}>
                    <td className="px-6 py-3.5">
                      <button className="text-left font-semibold text-au-purple hover:underline" onClick={() => setSelected(d.id)}>
                        {d.file_name}
                      </button>
                      <div className="mt-0.5 font-mono text-xs text-slate-400" title={d.sha256}>
                        sha256 {d.sha256.slice(0, 16)}… · {formatBytes(d.size_bytes)}
                      </div>
                      <div className="text-xs text-slate-500">
                        {d.source_owner} · {formatDateTime(d.ingested_at)}
                        {d.snapshot_retrieved_at && <> · retrieved {formatDateTime(d.snapshot_retrieved_at)}</>}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      {canEdit ? (
                        <Select className="h-9 w-56 text-sm" value={d.doc_type}
                                onChange={(e) => update.mutate({ id: d.id, body: { doc_type: e.target.value as DocumentType } })}>
                          {Object.entries(DOCUMENT_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                        </Select>
                      ) : DOCUMENT_TYPES[d.doc_type]}
                    </td>
                    <td className="px-4 py-3.5">
                      {canEdit ? (
                        <Select className={cn("h-9 w-40 text-sm font-medium", CONF_STYLE[d.confidentiality])} value={d.confidentiality}
                                onChange={(e) => update.mutate({ id: d.id, body: { confidentiality: e.target.value as Confidentiality } })}>
                          <option value="public">Public</option>
                          <option value="internal">Internal</option>
                          <option value="confidential">Confidential</option>
                        </Select>
                      ) : <span className={CONF_STYLE[d.confidentiality]}>{d.confidentiality}</span>}
                    </td>
                    <td className="px-4 py-3.5 tabular-nums">{d.page_count ?? "—"}</td>
                    <td className="px-4 py-3.5">
                      <StatusBadge status={running ? "processing" : d.status} />
                      {running && current && (
                        <div className="mt-2 w-36">
                          <Progress value={current.total ? (current.done / current.total) * 100 : 5} />
                          <div className="mt-1 text-xs text-slate-500">
                            {current.stage === "parse" ? `${current.done} / ${current.total} pages` : STAGE_LABEL[current.stage] ?? "Processing"}
                          </div>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex justify-end gap-2">
                        {canEdit && d.status === "failed" && (
                          <Button size="sm" variant="outline" onClick={() => retry(d)}>
                            <RotateCcw className="size-4" /> Retry
                          </Button>
                        )}
                        <a href={`/api/documents/${d.id}/file`} className="inline-flex h-8 items-center rounded-lg border border-slate-300 px-2.5 hover:bg-slate-100" title="Download original">
                          <Download className="size-4" />
                        </a>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {isLoading && <Empty>Loading…</Empty>}
        {docs?.length === 0 && <Empty>No documents yet. Drop the RHP above to begin.</Empty>}
      </Card>
      {selectedDoc && <PageViewer key={selectedDoc.id} doc={selectedDoc} />}
    </div>
  );
}
