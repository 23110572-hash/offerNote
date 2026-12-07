import { FileText, UploadCloud, X } from "lucide-react";
import { useRef, useState } from "react";
import { post, type DocumentRecord } from "@/lib/api";
import { cn, formatBytes } from "@/lib/utils";

export const ACCEPT = ".pdf,.png,.jpg,.jpeg,.xlsx,.docx";
const ALLOWED = ACCEPT.split(",");
const MAX_BYTES = 50 * 1024 * 1024;

export function Dropzone({
  files,
  onChange,
  compact,
  disabled,
}: {
  files: File[];
  onChange: (files: File[]) => void;
  compact?: boolean;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [rejected, setRejected] = useState<string[]>([]);

  function add(list: FileList | null) {
    if (!list || disabled) return;
    const next = [...files];
    const bad: string[] = [];
    for (const f of Array.from(list)) {
      const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
      if (!ALLOWED.includes(ext)) bad.push(`${f.name} (unsupported type)`);
      else if (f.size > MAX_BYTES) bad.push(`${f.name} (over 50 MB)`);
      else if (!next.some((x) => x.name === f.name && x.size === f.size)) next.push(f);
    }
    setRejected(bad);
    onChange(next);
  }

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-disabled={disabled}
        onClick={() => !disabled && input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && !disabled && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          add(e.dataTransfer.files);
        }}
        className={cn(
          "group flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 text-center transition-all duration-200",
          compact ? "py-6" : "py-10",
          over ? "scale-[1.01] border-au-orange bg-au-orange-light" : "border-[#ddd8e3] bg-[#faf9fc] hover:border-[#8b5498] hover:bg-au-purple-light/60",
          disabled && "pointer-events-none opacity-60",
        )}
      >
        <div className={cn("grid place-items-center rounded-full bg-white shadow-sm transition group-hover:scale-110", compact ? "size-12" : "size-16", over && "scale-110")}>
          <UploadCloud className={cn("text-au-purple", compact ? "size-6" : "size-8")} />
        </div>
        <div className="mt-3 font-semibold">
          {over ? "Drop files here" : <>Drag & drop files or <span className="text-au-purple underline-offset-2 group-hover:underline">browse</span></>}
        </div>
        <div className="mt-1 text-xs text-muted">PDF, image, Excel or Word, up to 50 MB each</div>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={ACCEPT}
          onChange={(e) => {
            add(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {rejected.length > 0 && <div className="mt-2 text-sm text-red-600">Not added: {rejected.join(", ")}</div>}
      {files.length > 0 && (
        <ul className="mt-3 max-h-48 space-y-1.5 overflow-y-auto">
          {files.map((f, i) => (
            <li key={`${f.name}-${f.size}`} className="fade-in flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm">
              <FileText className="size-4 shrink-0 text-au-purple" />
              <span className="min-w-0 flex-1 truncate">{f.name}</span>
              <span className="text-xs text-slate-500">{formatBytes(f.size)}</span>
              {!disabled && (
                <button
                  type="button"
                  onClick={() => onChange(files.filter((_, j) => j !== i))}
                  className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                  aria-label={`Remove ${f.name}`}
                >
                  <X className="size-4" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Uploads files one by one. Type, owner and confidentiality are detected by the server. */
export async function uploadFiles(workspaceId: string, files: File[], onProgress?: (index: number, file: File) => void) {
  const uploaded: DocumentRecord[] = [];
  const errors: string[] = [];
  for (const [i, file] of files.entries()) {
    onProgress?.(i, file);
    const fd = new FormData();
    fd.append("file", file);
    try {
      uploaded.push(await post<DocumentRecord>(`/api/workspaces/${workspaceId}/documents`, fd));
    } catch (e) {
      errors.push(`${file.name}: ${e instanceof Error ? e.message : String(e)}`);
    }
  }
  return { uploaded, errors };
}
