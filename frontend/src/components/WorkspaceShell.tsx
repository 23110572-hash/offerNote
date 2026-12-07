import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, TriangleAlert } from "lucide-react";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useParams } from "react-router";
import { Badge, Progress, StatusBadge } from "@/components/ui";
import { api, ApiError, post, type DocumentRecord, type Job, type Workspace } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { sleep } from "@/lib/utils";

interface ProcessingState {
  current: { documentId: string; fileName: string; stage: string; done: number; total: number } | null;
  error: string | null;
  retry: (doc: DocumentRecord) => Promise<void>;
}

const ProcessingContext = createContext<ProcessingState>({ current: null, error: null, retry: async () => {} });
export const useProcessing = () => useContext(ProcessingContext);

export const STAGE_LABEL: Record<string, string> = {
  parse: "Reading pages",
  ocr: "OCR reading tables",
  extract: "Extracting values",
  llm: "AI reading sections",
  gaps: "AI checking missing values",
  analyse: "Running checks",
  done: "Finishing",
};

export const wsKey = (id: string, ...rest: unknown[]) => ["ws", id, ...rest];

export function useWorkspace(id: string) {
  return useQuery({ queryKey: wsKey(id, "info"), queryFn: () => api<Workspace>(`/api/workspaces/${id}`), enabled: !!id });
}

export function useDocuments(id: string) {
  return useQuery({
    queryKey: wsKey(id, "documents"),
    queryFn: () => api<DocumentRecord[]>(`/api/workspaces/${id}/documents`),
    enabled: !!id,
  });
}

/** Key the shell by workspace so processing state never leaks between appraisals. */
export function WorkspaceRoute() {
  const { workspaceId = "" } = useParams();
  return <WorkspaceShell key={workspaceId} workspaceId={workspaceId} />;
}

function WorkspaceShell({ workspaceId }: { workspaceId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canProcess = hasRole(me, "analyst", "reviewer");
  const { data: ws } = useWorkspace(workspaceId);
  const { data: docs } = useDocuments(workspaceId);
  const [current, setCurrent] = useState<ProcessingState["current"]>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = useRef(false);
  const skip = useRef(new Set<string>());

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: ["ws", workspaceId] });
    qc.invalidateQueries({ queryKey: ["workspaces"] });
  };

  // Automatic pipeline: every uploaded document is parsed batch by batch; the server then
  // detects issuer details, extracts fields and reruns the analysis.
  useEffect(() => {
    if (!canProcess || busy.current || !docs) return;
    const next = docs.find(
      (d) => (d.status === "uploaded" || d.status === "processing") && (d.page_count ?? 0) > 0 && !skip.current.has(d.id),
    );
    if (!next) return;
    busy.current = true;
    (async () => {
      try {
        // Parsing reads the pages; the server then returns an enrichment job (OCR tables, extraction,
        // AI reading, analysis) and this same loop runs its steps.
        let job = await post<Job>(`/api/documents/${next.id}/process`);
        while (job.status === "pending" || job.status === "running") {
          setCurrent({
            documentId: next.id, fileName: next.file_name, stage: job.stage,
            done: Math.max(0, job.next_page - 1), total: job.total_pages,
          });
          const before = `${job.id}:${job.next_page}`;
          try {
            job = await post<Job>(`/api/jobs/${job.id}/run-batch`);
          } catch (e) {
            if (e instanceof ApiError && e.status === 409) {
              await sleep(2000); // another tab holds this batch
              job = await api<Job>(`/api/jobs/${job.id}`);
            } else throw e;
          }
          if (job.job_type === "enrich" && `${job.id}:${job.next_page}` !== before) refreshAll(); // show values as they arrive
        }
        if (job.status === "failed") {
          skip.current.add(next.id);
          setError(`${next.file_name}: ${job.last_error ?? "processing failed"}`);
        } else if (job.job_type === "enrich" && job.last_error) {
          setError(`${next.file_name}: one step was skipped and its values are left for review (${job.last_error})`);
        }
      } catch (e) {
        skip.current.add(next.id);
        setError(`${next.file_name}: ${e instanceof Error ? e.message : String(e)}`);
      } finally {
        busy.current = false;
        setCurrent(null);
        refreshAll();
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docs, canProcess]);

  async function retry(doc: DocumentRecord) {
    skip.current.delete(doc.id);
    setError(null);
    await post<Job>(`/api/documents/${doc.id}/process`);
    refreshAll();
  }

  const queued = docs?.filter((d) => (d.status === "uploaded" || d.status === "processing") && (d.page_count ?? 0) > 0).length ?? 0;

  return (
    <ProcessingContext.Provider value={{ current, error, retry }}>
      {ws && (
        <div className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-slate-200 pb-5">
          <div className="min-w-0">
            <div className="text-sm font-medium tracking-wide text-au-orange uppercase">{ws.name}</div>
            <div className="truncate text-2xl font-semibold text-slate-900">{ws.issuer_name}</div>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={ws.issue_type === "sme" ? "orange" : "purple"}>{ws.issue_type === "sme" ? "SME IPO" : "Mainboard IPO"}</Badge>
            <StatusBadge status={ws.status} />
          </div>
        </div>
      )}

      {current && (
        <div className="fade-in mb-6 rounded-2xl border border-au-purple/20 bg-au-purple-light/60 p-4">
          <div className="flex items-center justify-between gap-4 text-sm">
            <span className="flex items-center gap-2 font-medium text-au-purple-dark">
              <Loader2 className="size-4 animate-spin" /> {STAGE_LABEL[current.stage] ?? "Processing"} · {current.fileName}
              {queued > 1 && <span className="text-slate-500">· {queued - 1} more queued</span>}
            </span>
            <span className="tabular-nums text-slate-600">
              {current.stage === "parse" ? `${current.done} / ${current.total} pages` : `step ${Math.min(current.done + 1, current.total)} of ${current.total}`}
            </span>
          </div>
          <div className="mt-2">
            <Progress value={current.total ? (current.done / current.total) * 100 : 5} />
          </div>
          <div className="mt-1.5 text-xs text-slate-500">
            Keep this tab open until processing finishes.
          </div>
        </div>
      )}
      {error && !current && (
        <div className="mb-6 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" /> {error}
        </div>
      )}

      <Outlet />
    </ProcessingContext.Provider>
  );
}
