import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const IST = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? `${IST.format(new Date(iso))} IST` : "—";
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const n2 = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const n0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

/** Display only. Exact values stay as strings from the API. */
export function formatValue(value: string | number | null | undefined, unit: string): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  switch (unit) {
    case "inr_cr":
      return `₹${n2.format(n)} cr`;
    case "inr":
      return `₹${n2.format(n)}`;
    case "shares":
    case "count":
      return n0.format(n);
    case "pct":
      return `${n2.format(n)}%`;
    case "x":
      return `${n2.format(n)}x`;
    default:
      return String(value);
  }
}

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function download(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export const titleCase = (s: string) => s.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase());
