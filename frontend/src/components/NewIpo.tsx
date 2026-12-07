import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { useNavigate } from "react-router";
import { Dropzone, uploadFiles } from "@/components/Dropzone";
import { Button, ErrorBox, Progress } from "@/components/ui";
import { post, type Workspace } from "@/lib/api";

type Origin = { x: number; y: number };
const NewIpoContext = createContext<{ open: (e?: MouseEvent | Origin) => void }>({ open: () => {} });
export const useNewIpo = () => useContext(NewIpoContext);

export function NewIpoProvider({ children }: { children: ReactNode }) {
  const [origin, setOrigin] = useState<Origin | null>(null);
  const open = useCallback((e?: MouseEvent | Origin) => {
    if (e && "clientX" in e) setOrigin({ x: e.clientX, y: e.clientY });
    else setOrigin(e ?? { x: window.innerWidth / 2, y: window.innerHeight / 2 });
  }, []);
  return (
    <NewIpoContext.Provider value={{ open }}>
      {children}
      {origin && <NewIpoDialog origin={origin} onClosed={() => setOrigin(null)} />}
    </NewIpoContext.Provider>
  );
}

type Step = { label: string; done: number; total: number } | null;

function NewIpoDialog({ origin, onClosed }: { origin: Origin; onClosed: () => void }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const nameRef = useRef<HTMLInputElement>(null);
  const [closing, setClosing] = useState(false);
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [step, setStep] = useState<Step>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = step !== null;

  useEffect(() => {
    const t = setTimeout(() => nameRef.current?.focus(), 450);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !busy && close();
    window.addEventListener("keydown", onKey);
    return () => {
      clearTimeout(t);
      window.removeEventListener("keydown", onKey);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  function close() {
    setClosing(true);
    setTimeout(onClosed, 400);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setError(null);
    try {
      setStep({ label: "Creating workspace", done: 0, total: files.length + 1 });
      const ws = await post<Workspace>("/api/workspaces", { name: name.trim() });
      const { errors } = await uploadFiles(ws.id, files, (i, f) =>
        setStep({ label: `Uploading ${f.name}`, done: i + 1, total: files.length + 1 }),
      );
      setStep({ label: "Done", done: files.length + 1, total: files.length + 1 });
      qc.invalidateQueries({ queryKey: ["workspaces"] });
      if (errors.length) {
        setError(`Workspace created, but some files were not uploaded: ${errors.join("; ")}`);
        setTimeout(() => {
          onClosed();
          navigate(`/ipo/${ws.id}`);
        }, 2500);
        return;
      }
      onClosed();
      navigate(`/ipo/${ws.id}`);
    } catch (err) {
      setStep(null);
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const style = { "--ox": `${origin.x}px`, "--oy": `${origin.y}px` } as CSSProperties;

  return (
    <div
      className={`fixed inset-0 z-50 overflow-y-auto bg-[#222032]/35 backdrop-blur-[3px] ${closing ? "circle-hide" : "circle-reveal"}`}
      style={style}
      role="dialog"
      aria-modal="true"
      aria-label="New IPO appraisal"
      onMouseDown={(e) => e.target === e.currentTarget && !busy && close()}
    >
      <div className="flex min-h-full items-center justify-center p-6" onMouseDown={(e) => e.target === e.currentTarget && !busy && close()}>
        <form onSubmit={submit} className="pop-in relative w-full max-w-xl rounded-2xl border border-[#ddd8e3] bg-white p-7 shadow-2xl">
          <button
            type="button"
            onClick={close}
            disabled={busy}
            className="absolute top-4 right-4 rounded-md p-1.5 text-muted transition hover:bg-au-purple-light hover:text-au-purple disabled:opacity-40"
            aria-label="Close"
          >
            <X className="size-5" />
          </button>
          <h2 className="text-2xl font-semibold tracking-tight">New IPO appraisal</h2>

          <div className="mt-5">
            <label htmlFor="ipo-name" className="mb-2 block text-sm font-semibold">
              IPO name
            </label>
            <input
              id="ipo-name"
              ref={nameRef}
              required
              disabled={busy}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Enter IPO name"
              autoComplete="off"
              className="h-12 w-full rounded-md border border-[#ddd8e3] bg-white px-3.5 outline-none transition placeholder:text-[#a29aa9] focus:border-[#8b5498] focus:shadow-[0_0_0_4px_#632b6d10]"
            />
          </div>

          <div className="mt-5">
            <Dropzone files={files} onChange={setFiles} disabled={busy} />
          </div>

          {step && (
            <div className="mt-5 space-y-2">
              <div className="flex items-center justify-between text-sm">
                <span className="flex items-center gap-2 font-medium">
                  {step.label === "Done" && <CheckCircle2 className="size-4 text-emerald-600" />}
                  {step.label}
                </span>
                <span className="text-slate-500">
                  {step.done}/{step.total}
                </span>
              </div>
              <Progress value={(step.done / step.total) * 100} />
            </div>
          )}
          {error && (
            <div className="mt-4">
              <ErrorBox error={error} />
            </div>
          )}

          <div className="mt-6 flex items-center justify-end gap-3">
            <Button type="button" variant="ghost" onClick={close} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" loading={busy} disabled={!name.trim()}>
              Create appraisal
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
