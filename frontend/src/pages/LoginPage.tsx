import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { useLogin, useMe } from "@/lib/auth";
import "./login.css";

export function LoginPage() {
  const { data: me } = useMe();
  const login = useLogin();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);

  if (me) return <Navigate to={from} replace />;

  function submit(e: FormEvent) {
    e.preventDefault();
    login.mutate({ email, password }, { onSuccess: () => navigate(from, { replace: true }) });
  }

  return (
    <main className="ln">
      <section className="brand">
        <div className="pattern" aria-hidden="true">
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 900" preserveAspectRatio="xMidYMax slice">
            <defs>
              <pattern id="jaali" width="112" height="112" patternUnits="userSpaceOnUse">
                <path d="M56 0 70 42 112 56 70 70 56 112 42 70 0 56 42 42Z M0 0 42 14 56 56 14 42Z M112 0 98 42 56 56 70 14Z M0 112 14 70 56 56 42 98Z M112 112 70 98 56 56 98 70Z" fill="none" stroke="#d9b8df" strokeWidth="1" />
                <path d="M56 19 65 47 93 56 65 65 56 93 47 65 19 56 47 47Z" fill="none" stroke="#d9b8df" strokeWidth=".7" />
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill="url(#jaali)" />
          </svg>
        </div>
        <div className="linework" aria-hidden="true" />
        <div className="logo">
          <b>AU</b>
          <span>AU SMALL<br />FINANCE BANK</span>
        </div>
        <div className="hero">
          <div className="eyebrow">IPO appraisal workspace</div>
          <h1>
            <img src="/offernote-logo-white.png" alt="offerNote" style={{ width: "min(440px, 100%)", height: "auto", display: "block" }} />
          </h1>
          <h2>From prospectus to investment note.</h2>
          <p>Page-cited extraction, deterministic calculations, policy checks and human-approved IC notes.</p>
          <div className="features">
            <span><i /> Evidence first</span>
            <span><i /> Policy aware</span>
            <span><i /> Human approved</span>
          </div>
        </div>
        <div className="footer">
          <strong>AUreka 2026 · Team Yukti</strong>
          <br />
          Decision support only; humans approve every output.
        </div>
      </section>

      <section className="login">
        <div className="motion" aria-hidden="true">
          <svg viewBox="0 0 800 900" preserveAspectRatio="xMidYMid slice" fill="none">
            <g stroke="#bca3ca" strokeWidth="1" opacity=".30">
              <path d="M440 -40V50Q440 70 460 70H650Q670 70 670 90V180Q670 200 690 200H850" />
              <path d="M490 -40V25Q490 45 510 45H700Q720 45 720 65V145Q720 165 740 165H850" />
              <path d="M-50 715H95Q115 715 115 735V815Q115 835 135 835H330Q350 835 350 855V950" />
              <path d="M-50 765H45Q65 765 65 785V860Q65 880 85 880H280Q300 880 300 900V950" />
            </g>
            <g stroke="#8e569e" strokeWidth="1.8" opacity=".44">
              <path className="flow" d="M440 -40V50Q440 70 460 70H650Q670 70 670 90V180Q670 200 690 200H850" />
              <path className="flow" style={{ animationDelay: "-7s" }} d="M-50 715H95Q115 715 115 735V815Q115 835 135 835H330Q350 835 350 855V950" />
            </g>
            <g fill="#ba91c7">
              <circle className="pulse" cx="670" cy="90" r="4" />
              <circle className="pulse" cx="115" cy="755" r="4" />
              <circle className="pulse" cx="350" cy="855" r="3" />
            </g>
            <circle cx="720" cy="145" r="3" fill="#ff9d61" opacity=".7" />
          </svg>
        </div>
        <div className="top-label"><i /> Investment committee workspace</div>

        <div className="formwrap">
          <div className="lock">
            <svg width="23" height="23" fill="none" stroke="currentColor" strokeWidth="1.7" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="5" y="10" width="14" height="11" rx="2" />
              <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
            </svg>
          </div>
          <h2>Sign in</h2>
          <p className="sub">Accounts are created by an administrator.</p>
          <form onSubmit={submit}>
            <div className="field">
              <label htmlFor="email">Work email</label>
              <input id="email" type="email" placeholder="Enter your work email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="pass">Password</label>
              <input id="pass" className="pass" type={show ? "text" : "password"} placeholder="Enter your password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              <button className="show" type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}>
                {show ? "Hide" : "Show"}
              </button>
            </div>
            {login.error && (
              <p className="error" role="alert">{login.error instanceof Error ? login.error.message : String(login.error)}</p>
            )}
            <button className="submit" type="submit" disabled={login.isPending}>
              {login.isPending ? "Signing in…" : "Sign in"} <span aria-hidden="true">→</span>
            </button>
          </form>
        </div>
      </section>
    </main>
  );
}
