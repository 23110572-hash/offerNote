// Small shadcn-style UI primitives.
import { cva, type VariantProps } from "class-variance-authority";
import { Loader2, X } from "lucide-react";
import { useEffect, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg font-medium whitespace-nowrap transition-all focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-au-purple disabled:pointer-events-none disabled:opacity-50 active:scale-[0.98]",
  {
    variants: {
      variant: {
        primary: "bg-au-purple text-white shadow-sm hover:bg-au-purple-dark",
        accent: "bg-au-orange text-white shadow-sm hover:bg-orange-600",
        outline: "border border-slate-300 bg-white hover:bg-slate-50",
        ghost: "hover:bg-slate-100",
        danger: "bg-red-600 text-white hover:bg-red-700",
        success: "bg-emerald-600 text-white hover:bg-emerald-700",
      },
      size: { sm: "h-8 px-3 text-sm", md: "h-10 px-4 text-sm", lg: "h-12 px-6 text-base" },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export function Button({
  className,
  variant,
  size,
  loading,
  children,
  disabled,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof buttonVariants> & { loading?: boolean }) {
  return (
    <button className={cn(buttonVariants({ variant, size }), className)} disabled={disabled || loading} {...props}>
      {loading && <Loader2 className="size-4 animate-spin" />}
      {children}
    </button>
  );
}

const field =
  "w-full rounded-lg border border-slate-300 bg-white px-3 text-[0.95rem] shadow-xs outline-none transition focus:border-au-purple focus:ring-3 focus:ring-au-purple/15 disabled:bg-slate-100";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(field, "h-10", className)} {...props} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(field, "min-h-24 py-2", className)} {...props} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(field, "h-10 pr-8", className)} {...props} />;
}

export function Label({ children, htmlFor, hint }: { children: ReactNode; htmlFor?: string; hint?: string }) {
  return (
    <label htmlFor={htmlFor} className="mb-1.5 block text-sm font-medium text-slate-700">
      {children}
      {hint && <span className="ml-1 font-normal text-slate-500">{hint}</span>}
    </label>
  );
}

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-2xl border border-slate-200 bg-white shadow-sm", className)} {...props} />;
}

export function CardHeader({ title, description, action }: { title: ReactNode; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 px-6 py-4">
      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        {description && <p className="mt-0.5 text-sm text-slate-500">{description}</p>}
      </div>
      {action}
    </div>
  );
}

const badgeTones = {
  slate: "bg-slate-100 text-slate-700",
  purple: "bg-au-purple-light text-au-purple",
  orange: "bg-au-orange-light text-orange-700",
  green: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200",
  red: "bg-red-50 text-red-700 ring-1 ring-red-200",
  amber: "bg-amber-50 text-amber-800 ring-1 ring-amber-200",
  blue: "bg-sky-50 text-sky-700 ring-1 ring-sky-200",
};
export type Tone = keyof typeof badgeTones;

export function Badge({ tone = "slate", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold", badgeTones[tone], className)}>
      {children}
    </span>
  );
}

const STATUS_TONES: Record<string, Tone> = {
  pass: "green", ok: "green", validated: "green", approved: "green", parsed: "green", resolved: "green", active: "green", completed: "green",
  fail: "red", breach: "red", error: "red", critical: "red", failed: "red", rejected: "red", conflict: "red",
  manual_review: "amber", needs_review: "amber", major: "amber", in_review: "amber", unavailable: "amber", missing: "amber", blocked: "red",
  conditional: "blue", extracted: "blue", processing: "blue", draft: "slate", minor: "slate", not_meaningful: "slate",
  not_applicable: "slate", superseded: "slate", retired: "slate", cleared: "slate", open: "orange", uploaded: "slate",
};
const STATUS_TEXT: Record<string, string> = {
  pass: "Pass", fail: "Fail", manual_review: "Manual review", conditional: "Conditional", breach: "Breach", blocked: "Blocked",
  needs_review: "Needs review", in_review: "In review", not_meaningful: "Not meaningful", not_applicable: "Not applicable", ok: "OK",
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  return <Badge tone={STATUS_TONES[status] ?? "slate"}>{label ?? STATUS_TEXT[status] ?? status.replaceAll("_", " ")}</Badge>;
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">
      {error instanceof Error ? error.message : String(error)}
    </div>
  );
}

export function Notice({ tone = "amber", children, icon }: { tone?: "amber" | "blue" | "red" | "green" | "purple"; children: ReactNode; icon?: ReactNode }) {
  const tones = {
    amber: "border-amber-200 bg-amber-50 text-amber-900",
    blue: "border-sky-200 bg-sky-50 text-sky-900",
    red: "border-red-200 bg-red-50 text-red-800",
    green: "border-emerald-200 bg-emerald-50 text-emerald-900",
    purple: "border-au-purple/20 bg-au-purple-light text-au-purple-dark",
  };
  return (
    <div className={cn("flex items-start gap-3 rounded-xl border px-4 py-3 text-sm", tones[tone])}>
      {icon && <span className="mt-0.5 shrink-0">{icon}</span>}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export function PageTitle({ title, subtitle, action }: { title: string; subtitle?: string; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[1.7rem] leading-tight font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-slate-500">{subtitle}</p>}
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-6 py-12 text-center text-slate-500">{children}</div>;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("size-5 animate-spin text-au-purple", className)} />;
}

export function Progress({ value, tone = "orange" }: { value: number; tone?: "orange" | "purple" | "red" | "green" }) {
  const colors = { orange: "bg-au-orange", purple: "bg-au-purple", red: "bg-red-500", green: "bg-emerald-500" };
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
      <div className={cn("h-full rounded-full transition-all duration-500", colors[tone])} style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { value: T; label: ReactNode }[] }) {
  return (
    <div className="inline-flex flex-wrap gap-1 rounded-xl bg-slate-100 p-1">
      {items.map((it) => (
        <button
          key={it.value}
          onClick={() => onChange(it.value)}
          className={cn("rounded-lg px-3.5 py-1.5 text-sm font-medium transition", value === it.value ? "bg-white text-au-purple shadow-sm" : "text-slate-600 hover:text-slate-900")}
        >
          {it.label}
        </button>
      ))}
    </div>
  );
}

export function Drawer({ open, onClose, title, children, width = "max-w-3xl" }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; width?: string }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div className="fade-in absolute inset-0 bg-slate-900/40" onClick={onClose} />
      <div className={cn("slide-in-right relative flex h-full w-full flex-col bg-white shadow-2xl", width)} role="dialog" aria-modal="true">
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div className="min-w-0 text-lg font-semibold">{title}</div>
          <button onClick={onClose} className="rounded-lg p-1.5 hover:bg-slate-100" aria-label="Close">
            <X className="size-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
      </div>
    </div>
  );
}

export function Stat({ label, value, tone, hint, onClick }: { label: string; value: ReactNode; tone?: string; hint?: ReactNode; onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!onClick}
      className={cn("rounded-2xl border border-slate-200 bg-white p-5 text-left shadow-sm transition", onClick && "hover:-translate-y-0.5 hover:border-au-purple/40 hover:shadow-md")}
    >
      <div className="text-sm font-medium text-slate-500">{label}</div>
      <div className={cn("mt-1 text-2xl font-semibold", tone)}>{value}</div>
      {hint && <div className="mt-1 text-sm text-slate-500">{hint}</div>}
    </button>
  );
}
