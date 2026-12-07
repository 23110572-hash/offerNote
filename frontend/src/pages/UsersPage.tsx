import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Navigate } from "react-router";
import { Badge, Button, Card, CardHeader, ErrorBox, Input, Label, PageTitle, Select } from "@/components/ui";
import { api, patch, post, type Confidentiality, type Role, type User } from "@/lib/api";
import { hasRole, useMe } from "@/lib/auth";
import { formatDateTime } from "@/lib/utils";

const ROLES: Role[] = ["analyst", "reviewer", "viewer", "admin"];
const LEVELS: Confidentiality[] = ["public", "internal", "confidential"];

function CreateUser() {
  const qc = useQueryClient();
  const [form, setForm] = useState({ email: "", full_name: "", password: "", role: "analyst" as Role, clearance: "internal" as Confidentiality });
  const create = useMutation({
    mutationFn: () => post<User>("/api/users", form),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      setForm({ ...form, email: "", full_name: "", password: "" });
    },
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <Card className="mb-6">
      <CardHeader title="Create account" description="Passwords need 12+ characters with upper- and lower-case letters and a digit." />
      <form onSubmit={submit} className="grid gap-4 p-5 md:grid-cols-5">
        <div><Label htmlFor="u-name">Full name</Label><Input id="u-name" required value={form.full_name} onChange={set("full_name")} /></div>
        <div><Label htmlFor="u-email">Email</Label><Input id="u-email" type="email" required value={form.email} onChange={set("email")} /></div>
        <div><Label htmlFor="u-pass">Initial password</Label><Input id="u-pass" type="password" autoComplete="new-password" required value={form.password} onChange={set("password")} /></div>
        <div>
          <Label htmlFor="u-role">Role</Label>
          <Select id="u-role" value={form.role} onChange={set("role")}>{ROLES.map((r) => <option key={r}>{r}</option>)}</Select>
        </div>
        <div>
          <Label htmlFor="u-clear">Clearance</Label>
          <Select id="u-clear" value={form.clearance} onChange={set("clearance")}>{LEVELS.map((l) => <option key={l}>{l}</option>)}</Select>
        </div>
        <div className="flex items-center gap-3 md:col-span-5">
          <Button type="submit" disabled={create.isPending}>Create account</Button>
          <ErrorBox error={create.error} />
        </div>
      </form>
    </Card>
  );
}

export function UsersPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["users"], queryFn: () => api<User[]>("/api/users"), enabled: hasRole(me) });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Partial<User> }) => patch<User>(`/api/users/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }),
  });

  if (!hasRole(me)) return <Navigate to="/" replace />;

  return (
    <div>
      <PageTitle title="Users" subtitle="Role sets what a user can do. Clearance sets which documents they can see." />
      <CreateUser />
      <ErrorBox error={error ?? update.error} />
      <Card>
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs text-slate-500 uppercase">
            <tr>
              <th className="px-5 py-3 font-medium">User</th>
              <th className="px-5 py-3 font-medium">Role</th>
              <th className="px-5 py-3 font-medium">Clearance</th>
              <th className="px-5 py-3 font-medium">Last login</th>
              <th className="px-5 py-3 font-medium">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data?.map((u) => {
              const self = u.id === me?.id;
              return (
                <tr key={u.id}>
                  <td className="px-5 py-3"><div className="font-medium">{u.full_name}</div><div className="text-xs text-slate-500">{u.email}</div></td>
                  <td className="px-5 py-3">
                    <Select className="w-32" value={u.role} disabled={self} onChange={(e) => update.mutate({ id: u.id, body: { role: e.target.value as Role } })}>
                      {ROLES.map((r) => <option key={r}>{r}</option>)}
                    </Select>
                  </td>
                  <td className="px-5 py-3">
                    <Select className="w-36" value={u.clearance} onChange={(e) => update.mutate({ id: u.id, body: { clearance: e.target.value as Confidentiality } })}>
                      {LEVELS.map((l) => <option key={l}>{l}</option>)}
                    </Select>
                  </td>
                  <td className="px-5 py-3 text-xs text-slate-500">{formatDateTime(u.last_login_at)}</td>
                  <td className="px-5 py-3">
                    <div className="flex items-center gap-2">
                      <Badge tone={u.is_active ? "green" : "slate"}>{u.is_active ? "active" : "disabled"}</Badge>
                      {!self && (
                        <Button size="sm" variant="outline" onClick={() => update.mutate({ id: u.id, body: { is_active: !u.is_active } })}>
                          {u.is_active ? "Disable" : "Enable"}
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
