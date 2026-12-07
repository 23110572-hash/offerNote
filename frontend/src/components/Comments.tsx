import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageSquare } from "lucide-react";
import { useState } from "react";
import { Button, ErrorBox, Textarea } from "@/components/ui";
import { api, post, type Comment } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatDateTime } from "@/lib/utils";

export function Comments({ workspaceId, entityType, entityId }: { workspaceId: string; entityType: string; entityId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const key = ["ws", workspaceId, "comments", entityType, entityId];
  const [body, setBody] = useState("");
  const { data } = useQuery({
    queryKey: key,
    queryFn: () =>
      api<Comment[]>(`/api/workspaces/${workspaceId}/comments?entity_type=${encodeURIComponent(entityType)}&entity_id=${encodeURIComponent(entityId)}`),
  });
  const add = useMutation({
    mutationFn: () => post(`/api/workspaces/${workspaceId}/comments`, { entity_type: entityType, entity_id: entityId, body }),
    onSuccess: () => {
      setBody("");
      qc.invalidateQueries({ queryKey: key });
    },
  });

  return (
    <div>
      <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-700">
        <MessageSquare className="size-4" /> Reviewer comments ({data?.length ?? 0})
      </div>
      <ul className="space-y-2">
        {data?.map((c) => (
          <li key={c.id} className="rounded-lg bg-slate-50 px-3 py-2 text-sm">
            <div className="text-xs text-slate-500">
              {c.author} · {formatDateTime(c.created_at)}
            </div>
            <div className="mt-0.5 whitespace-pre-wrap">{c.body}</div>
          </li>
        ))}
      </ul>
      {me?.role !== "viewer" && (
        <form
          className="mt-2 space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (body.trim()) add.mutate();
          }}
        >
          <Textarea value={body} onChange={(e) => setBody(e.target.value)} placeholder="Add a comment" className="min-h-16" />
          <ErrorBox error={add.error} />
          <Button size="sm" variant="outline" type="submit" loading={add.isPending} disabled={!body.trim()}>
            Comment
          </Button>
        </form>
      )}
    </div>
  );
}
