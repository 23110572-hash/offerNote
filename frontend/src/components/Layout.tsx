import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookCheck,
  Building2,
  FileSpreadsheet,
  FileStack,
  FileText,
  History,
  LayoutDashboard,
  LayoutGrid,
  LogOut,
  Plus,
  ScrollText,
  ShieldCheck,
  Table2,
  Users,
} from "lucide-react";
import type { ReactNode } from "react";
import { NavLink, Outlet, useNavigate, useParams } from "react-router";
import { NewIpoProvider, useNewIpo } from "@/components/NewIpo";
import { api, type Workspace } from "@/lib/api";
import { hasRole, useLogout, useMe } from "@/lib/auth";
import { cn } from "@/lib/utils";

function Item({ to, icon, children, end }: { to: string; icon: ReactNode; children: ReactNode; end?: boolean }) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-3 rounded-md px-3 py-1.5 text-sm text-[#f7eaf8] transition hover:bg-white/8",
          isActive && "border border-white/15 bg-white/10 font-semibold text-white",
        )
      }
    >
      {icon}
      <span className="truncate">{children}</span>
    </NavLink>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-4">
      <div className="flex items-center gap-2 truncate px-3 pb-1 text-[0.68rem] font-semibold tracking-[0.14em] text-[#efd7f1] uppercase">
        <span className="h-0.5 w-4 shrink-0 bg-[#ff8b36]" />
        <span className="truncate">{title}</span>
      </div>
      <div className="space-y-0.5">{children}</div>
    </div>
  );
}

const ic = "size-4 shrink-0";

function Sidebar() {
  const { data: me } = useMe();
  const logout = useLogout();
  const navigate = useNavigate();
  const { open } = useNewIpo();
  const { workspaceId } = useParams();
  const { data: ws } = useQuery({
    queryKey: ["ws", workspaceId, "info"],
    queryFn: () => api<Workspace>(`/api/workspaces/${workspaceId}`),
    enabled: !!workspaceId,
  });
  const base = `/ipo/${workspaceId}`;

  return (
    <aside className="brand-panel flex h-full w-64 shrink-0 flex-col overflow-hidden text-white">
      <div className="shrink-0 px-5 pt-4 pb-2">
        <NavLink to="/" className="block">
          <img src="/offernote-logo-white.png" alt="offerNote - From Prospectus to Investment Note" className="h-auto w-full py-2" />
        </NavLink>
      </div>

      <nav className="flex-1 overflow-hidden px-4 pb-2">
        {hasRole(me, "analyst") && (
          <button
            onClick={(e) => open(e)}
            className="mb-3 flex w-full items-center justify-center gap-2 rounded-md bg-au-orange px-3 py-2.5 text-sm font-semibold transition hover:-translate-y-px hover:bg-[#f2731a]"
          >
            <Plus className="size-4" /> New IPO Appraisal
          </button>
        )}
        <Item to="/" end icon={<LayoutDashboard className={ic} />}>
          Dashboard
        </Item>

        {workspaceId && (
          <Section title={ws ? ws.issuer_name : "IPO appraisal"}>
            <Item to={base} end icon={<LayoutGrid className={ic} />}>Overview</Item>
            <Item to={`${base}/documents`} icon={<FileStack className={ic} />}>IPO Documents</Item>
            <Item to={`${base}/extracted`} icon={<Table2 className={ic} />}>Extracted Data</Item>
            <Item to={`${base}/working`} icon={<FileSpreadsheet className={ic} />}>IPO Working</Item>
            <Item to={`${base}/compliance`} icon={<ShieldCheck className={ic} />}>Policy Compliance</Item>
            <Item to={`${base}/ic-notes`} icon={<FileText className={ic} />}>IC Notes</Item>
            <Item to={`${base}/exceptions`} icon={<AlertTriangle className={ic} />}>Exception Report</Item>
            <Item to={`${base}/audit`} icon={<History className={ic} />}>Audit Trail</Item>
          </Section>
        )}

        <Section title="Configuration">
          <Item to="/config/policies" icon={<BookCheck className={ic} />}>Investment Policies</Item>
          <Item to="/config/exposure" icon={<Building2 className={ic} />}>Capital Market Exposure</Item>
          <Item to="/config/templates" icon={<ScrollText className={ic} />}>Report Templates</Item>
          {hasRole(me) && <Item to="/config/users" icon={<Users className={ic} />}>Users</Item>}
        </Section>
      </nav>

      {me && (
        <div className="flex shrink-0 items-center gap-3 border-t border-white/10 px-5 py-3">
          <div className="grid size-9 shrink-0 place-items-center rounded-full bg-au-orange text-sm font-semibold">
            {me.full_name.slice(0, 1).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate font-medium">{me.full_name}</div>
            <div className="truncate text-xs text-[#e7d5e9]">
              {me.role} · {me.clearance}
            </div>
          </div>
          <button
            onClick={() => logout.mutate(undefined, { onSettled: () => navigate("/login") })}
            className="rounded-md p-2 text-[#e7d5e9] hover:bg-white/10 hover:text-white"
            title="Sign out"
            aria-label="Sign out"
          >
            <LogOut className="size-5" />
          </button>
        </div>
      )}
    </aside>
  );
}

export function Layout() {
  return (
    <NewIpoProvider>
      <div className="flex h-full">
        <Sidebar />
        <main className="app-canvas min-w-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[90rem] px-8 py-8">
            <Outlet />
          </div>
        </main>
      </div>
    </NewIpoProvider>
  );
}
