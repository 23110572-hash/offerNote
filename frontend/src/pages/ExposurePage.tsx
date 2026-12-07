import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button, Card, CardHeader, Drawer, Empty, ErrorBox, Input, Label, PageTitle, Progress, Select, Tabs, Textarea } from "@/components/ui";
import { api, post, type Exposure } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { formatDateTime, formatValue } from "@/lib/utils";

interface ExposuresResponse {
  categories: Record<string, string>;
  exposures: Exposure[];
}

const today = () => new Date().toISOString().slice(0, 10);

export function ExposurePage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canEdit = hasRole(me, "reviewer");
  const [view, setView] = useState<"current" | "history">("current");
  const [editing, setEditing] = useState<Exposure | "new" | null>(null);
  const [form, setForm] = useState({ category: "industry_group", name: "", limit_cr: "", utilised_cr: "", as_of: today(), source: "", reason: "" });
  const { data, error } = useQuery({ queryKey: ["exposures"], queryFn: () => api<ExposuresResponse>("/api/exposures") });
  const done = () => { setEditing(null); qc.invalidateQueries({ queryKey: ["exposures"] }); qc.invalidateQueries({ queryKey: ["ws"] }); };
  const save = useMutation({
    mutationFn: () => (editing && editing !== "new" ? post(`/api/exposures/${editing.id}/revise`, form) : post("/api/exposures", form)),
    onSuccess: done,
  });
  const retire = useMutation({ mutationFn: (id: string) => post(`/api/exposures/${id}/retire`), onSuccess: done });

  function openEditor(e: Exposure | "new") {
    setEditing(e);
    setForm(e === "new"
      ? { category: "industry_group", name: "", limit_cr: "", utilised_cr: "", as_of: today(), source: "", reason: "" }
      : { category: e.category, name: e.name, limit_cr: e.limit_cr, utilised_cr: e.utilised_cr, as_of: e.as_of, source: e.source, reason: "" });
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  const rows = (data?.exposures ?? []).filter((e) => (view === "current" ? e.is_current : true));

  return (
    <div>
      <PageTitle
        title="Capital Market Exposure"
        subtitle="Enter the current limits and amounts used. Policy checks use these figures."
        action={canEdit && <Button onClick={() => openEditor("new")}><Plus className="size-4" /> Add position</Button>}
      />
      <ErrorBox error={error ?? retire.error} />
      <div className="mb-4">
        <Tabs value={view} onChange={setView} items={[{ value: "current", label: "Current" }, { value: "history", label: "Full history" }]} />
      </div>
      <Card className="overflow-hidden">
        <CardHeader title="Positions" description="Use “*” as the name for a default issuer or group limit." />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold text-slate-500 uppercase">
              <tr>
                <th className="px-6 py-2.5">Category</th><th className="px-4 py-2.5">Name</th>
                <th className="px-4 py-2.5 text-right">Limit</th><th className="px-4 py-2.5 text-right">Utilised</th>
                <th className="px-4 py-2.5 w-48">Utilisation</th><th className="px-4 py-2.5">As of</th><th className="px-4 py-2.5">Source</th><th />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((e) => {
                const pct = Number(e.limit_cr) ? (Number(e.utilised_cr) / Number(e.limit_cr)) * 100 : 0;
                return (
                  <tr key={e.id} className={e.is_current ? "" : "text-slate-400"}>
                    <td className="px-6 py-3">{e.category_label}</td>
                    <td className="px-4 py-3 font-medium">{e.name}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{formatValue(e.limit_cr, "inr_cr")}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{formatValue(e.utilised_cr, "inr_cr")}</td>
                    <td className="px-4 py-3"><Progress value={pct} tone={pct > 100 ? "red" : pct > 85 ? "orange" : "green"} /><div className="mt-1 text-xs">{pct.toFixed(1)}% · headroom {formatValue(e.headroom_cr, "inr_cr")}</div></td>
                    <td className="px-4 py-3">{e.as_of}</td>
                    <td className="px-4 py-3 text-xs">{e.source}<div className="text-slate-400">{e.created_by} · {formatDateTime(e.created_at)}</div></td>
                    <td className="px-4 py-3 text-right">
                      {canEdit && e.is_current && (
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="ghost" onClick={() => openEditor(e)}><Pencil className="size-4" /></Button>
                          <Button size="sm" variant="ghost" onClick={() => retire.mutate(e.id)}>Retire</Button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {rows.length === 0 && <Empty>No exposure positions recorded. Add the Capital Market Exposure summary positions as on the latest date.</Empty>}
      </Card>

      <Drawer open={!!editing} onClose={() => setEditing(null)} title={editing === "new" ? "Add exposure position" : "Revise position"} width="max-w-xl">
        <form className="space-y-4" onSubmit={submit}>
          <div>
            <Label htmlFor="ec">Category</Label>
            <Select id="ec" value={form.category} disabled={editing !== "new"} onChange={(e) => setForm({ ...form, category: e.target.value })}>
              {data && Object.entries(data.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
          </div>
          <div>
            <Label htmlFor="en" hint="(issuer or group name, or * for default)">Name</Label>
            <Input id="en" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><Label htmlFor="el">Limit (₹ crore)</Label><Input id="el" value={form.limit_cr} onChange={(e) => setForm({ ...form, limit_cr: e.target.value })} required /></div>
            <div><Label htmlFor="eu">Utilised (₹ crore)</Label><Input id="eu" value={form.utilised_cr} onChange={(e) => setForm({ ...form, utilised_cr: e.target.value })} required /></div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div><Label htmlFor="ea">As of</Label><Input id="ea" type="date" max={today()} value={form.as_of} onChange={(e) => setForm({ ...form, as_of: e.target.value })} required /></div>
            <div><Label htmlFor="es">Source</Label><Input id="es" value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })} required placeholder="CME summary 30-Sep-2026" /></div>
          </div>
          <div><Label htmlFor="er">Reason</Label><Textarea id="er" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></div>
          <ErrorBox error={save.error} />
          <Button type="submit" loading={save.isPending}>Save</Button>
        </form>
      </Drawer>
    </div>
  );
}
