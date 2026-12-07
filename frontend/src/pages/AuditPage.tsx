import { useMutation, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useParams } from "react-router";
import { Button, Card, Empty, ErrorBox, PageTitle } from "@/components/ui";
import { api, post, type AuditEvent, type Report } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { download, formatDateTime } from "@/lib/utils";

function Json({ value }: { value: Record<string, unknown> | null }) {
  if (!value) return <span className="text-slate-400">—</span>;
  return (
    <dl className="space-y-0.5 text-xs">
      {Object.entries(value).map(([k, v]) => (
        <div key={k} className="flex gap-1">
          <dt className="text-slate-500">{k}:</dt>
          <dd className="font-mono break-all">{String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AuditPage() {
  const { workspaceId = "" } = useParams();
  const { data: me } = useMe();
  const { data, isLoading, error } = useQuery({
    queryKey: ["ws", workspaceId, "audit"],
    queryFn: () => api<AuditEvent[]>(`/api/workspaces/${workspaceId}/audit?limit=1000`),
  });
  const exp = useMutation({
    mutationFn: () => post<Report>(`/api/workspaces/${workspaceId}/reports/audit_trail`),
    onSuccess: (r) => download(`/api/reports/${r.id}/download`),
  });

  return (
    <div>
      <PageTitle
        title="Audit Trail"
        subtitle="Every action and correction, with who made it and why."
        action={me?.role !== "viewer" && <Button variant="outline" onClick={() => exp.mutate()} loading={exp.isPending}><Download className="size-4" /> Export Excel</Button>}
      />
      <ErrorBox error={error ?? exp.error} />
      <Card>
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs text-slate-500 uppercase">
            <tr>
              <th className="px-5 py-3 font-medium">Time</th>
              <th className="px-5 py-3 font-medium">Actor</th>
              <th className="px-5 py-3 font-medium">Action</th>
              <th className="px-5 py-3 font-medium">Before</th>
              <th className="px-5 py-3 font-medium">After</th>
              <th className="px-5 py-3 font-medium">Reason</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 align-top">
            {data?.map((e) => (
              <tr key={e.id}>
                <td className="px-5 py-3 text-xs whitespace-nowrap text-slate-500">{formatDateTime(e.created_at)}</td>
                <td className="px-5 py-3">{e.actor_label}</td>
                <td className="px-5 py-3">
                  <div className="font-medium">{e.action.replaceAll("_", " ")}</div>
                  <div className="text-xs text-slate-500">{e.entity_type}</div>
                </td>
                <td className="px-5 py-3"><Json value={e.before} /></td>
                <td className="px-5 py-3"><Json value={e.after} /></td>
                <td className="px-5 py-3 text-xs">{e.reason ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <Empty>Loading…</Empty>}
        {data?.length === 0 && <Empty>No events yet.</Empty>}
      </Card>
    </div>
  );
}
