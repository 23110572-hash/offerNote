import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Card, CardHeader, ErrorBox, Input, Label, Notice, PageTitle, Textarea } from "@/components/ui";
import { api, post, type Template, type TemplateItem } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { formatDateTime } from "@/lib/utils";

function TemplateEditor({ t, history }: { t: Template; history: Template[] }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isAdmin = hasRole(me);
  const listKey = t.kind === "ic_note" ? "sections" : "sheets";
  const [items, setItems] = useState<TemplateItem[]>(t.config[listKey] ?? []);
  const [title, setTitle] = useState(t.config.title);
  const [years, setYears] = useState(t.config.financial_years);
  const [disclaimer, setDisclaimer] = useState(t.config.disclaimer ?? "");
  useEffect(() => { setItems(t.config[listKey] ?? []); setTitle(t.config.title); setYears(t.config.financial_years); setDisclaimer(t.config.disclaimer ?? ""); }, [t, listKey]);

  const save = useMutation({
    mutationFn: () => post(`/api/templates/${t.kind}`, {
      name: t.name, config: { title, financial_years: years, [listKey]: items, ...(t.kind === "ic_note" ? { disclaimer } : {}) },
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["templates"] }),
  });
  const move = (i: number, d: number) => {
    const next = [...items];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    setItems(next);
  };

  return (
    <Card>
      <CardHeader title={t.kind === "ic_note" ? "IC Note (Word / PDF)" : "IPO Working (Excel)"} description={`${t.name} · v${t.version} · ${formatDateTime(t.created_at)} · ${history.length} version(s)`} />
      <div className="space-y-4 p-6">
        <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
          <div><Label>Title</Label><Input value={title} disabled={!isAdmin} onChange={(e) => setTitle(e.target.value)} /></div>
          <div><Label>Fiscal years shown</Label><Input type="number" min={1} max={6} value={years} disabled={!isAdmin} onChange={(e) => setYears(Number(e.target.value))} /></div>
        </div>
        <div>
          <Label>{t.kind === "ic_note" ? "Sections" : "Sheets"} (order and visibility)</Label>
          <ul className="space-y-1.5">
            {items.map((it, i) => (
              <li key={it.key} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5">
                <input type="checkbox" checked={it.enabled} disabled={!isAdmin} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, enabled: e.target.checked } : x)))} />
                <Input className="h-8 flex-1 border-transparent shadow-none" value={it.title} disabled={!isAdmin} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))} />
                {isAdmin && (
                  <>
                    <button type="button" disabled={i === 0} onClick={() => move(i, -1)} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ArrowUp className="size-4" /></button>
                    <button type="button" disabled={i === items.length - 1} onClick={() => move(i, 1)} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ArrowDown className="size-4" /></button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </div>
        {t.kind === "ic_note" && <div><Label>Disclaimer</Label><Textarea value={disclaimer} disabled={!isAdmin} onChange={(e) => setDisclaimer(e.target.value)} /></div>}
        <ErrorBox error={save.error} />
        {isAdmin ? <Button onClick={() => save.mutate()} loading={save.isPending}>Save as v{t.version + 1}</Button> : <Notice tone="blue">Only admins can change templates.</Notice>}
      </div>
    </Card>
  );
}

export function TemplatesPage() {
  const { data, error } = useQuery({ queryKey: ["templates"], queryFn: () => api<Template[]>("/api/templates") });
  return (
    <div>
      <PageTitle title="Report Templates" subtitle="Choose which sections appear in generated reports, and their order." />
      <ErrorBox error={error} />
      <div className="grid gap-6 xl:grid-cols-2">
        {(["ic_note", "ipo_working"] as const).map((kind) => {
          const active = data?.find((t) => t.kind === kind && t.is_active);
          return active ? <TemplateEditor key={active.id} t={active} history={data!.filter((t) => t.kind === kind)} /> : null;
        })}
      </div>
    </div>
  );
}
