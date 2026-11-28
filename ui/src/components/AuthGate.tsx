// Who may see the app: this machine during setup (and after, unless
// server.trust_localhost is off), anyone signed in with the admin key, and no one
// else. Before there is an admin key, the setup screen makes one and shows it once.
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { api, type AuthState } from '../api/client';
import { copyText, errText } from '../pages/settings/util';
import { Bare, useApp } from './Shell';
import { Loading } from './kit';

const box: React.CSSProperties = { maxWidth: 520, margin: '12vh auto', padding: '28px 30px', border: '1px solid var(--border)', borderRadius: 14, display: 'flex', flexDirection: 'column', gap: 14 };
const dim: React.CSSProperties = { color: 'var(--dim)', fontSize: 13.5, lineHeight: 1.5 };

function ShowKey({ k, onDone }: { k: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <>
      <h1 style={{ margin: 0, fontSize: 22 }}>Your admin key</h1>
      <p style={dim}>This is the only time it is shown. Keep it in a password manager: you need it to sign in from other machines, and apps can use it as <span className="mono">X-Api-Key</span>. Lost it? Run <span className="mono">marcarr admin-key</span> on the server for a new one.</p>
      <div className="mono" style={{ padding: '12px 14px', border: '1px solid var(--accent)', borderRadius: 10, overflowWrap: 'anywhere', userSelect: 'all' }}>{k}</div>
      <div style={{ display: 'flex', gap: 8 }}>
        <button type="button" className="btn pri" onClick={async () => setCopied(await copyText(k))}>{copied ? 'Copied' : 'Copy key'}</button>
        <button type="button" className="btn" onClick={onDone}>I have saved it</button>
      </div>
    </>
  );
}

export function AuthGate({ children }: { children: ReactNode }) {
  const { refreshStatus } = useApp();
  const [state, setState] = useState<AuthState | null>(null);
  const [error, setError] = useState('');
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState<string | null>(null);

  const check = useCallback(() => {
    api.authState().then((s) => { setState(s); setError(''); }, (e) => setError(errText(e)));
  }, []);
  useEffect(() => {
    check();
    window.addEventListener('marcarr:auth', check);
    return () => window.removeEventListener('marcarr:auth', check);
  }, [check]);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try { await fn(); } catch (e) { setError(errText(e)); }
    setBusy(false);
  };
  const setup = () => run(async () => { const r = await api.setupAdmin(input.trim() || undefined); setInput(''); setFresh(r.key); });
  const login = () => run(async () => { await api.login(input.trim()); setInput(''); check(); refreshStatus(); });
  const done = () => { setFresh(null); check(); refreshStatus(); };

  if (fresh) return <Bare><div style={box}><ShowKey k={fresh} onDone={done} /></div></Bare>;
  if (!state) return <Bare>{error ? <div style={box}><p style={dim}>{error}</p><button type="button" className="btn" onClick={check}>Try again</button></div> : <Loading />}</Bare>;

  if (!state.setup_done) {
    return (
      <Bare>
        <div style={box}>
          <h1 style={{ margin: 0, fontSize: 22 }}>Make your admin key</h1>
          <p style={dim}>Marcarr now asks for a key from every other machine. The admin key is yours: it signs you in here and from other devices. {state.local ? 'You are on the machine Marcarr runs on, so you can make it now.' : 'You are on another machine: enter the setup code printed in Marcarr\'s log when it started (docker logs <container>).'}</p>
          {!state.local ? (
            <input className="inp mono" placeholder="Setup code, like 1A2B-3C4D-5E6F" aria-label="Setup code" value={input} autoFocus onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') setup(); }} />
          ) : null}
          <div><button type="button" className="btn pri" disabled={busy} onClick={setup}>Make the admin key</button></div>
          <p style={dim}>Or, on the server: set <span className="mono">MARCARR_ADMIN_KEY</span> (or <span className="mono">MARCARR_ADMIN_KEY_FILE</span>) and restart, or run <span className="mono">marcarr admin-key</span> (Docker: <span className="mono">docker exec -it &lt;container&gt; marcarr admin-key</span>) and sign in with what it prints.</p>
          {error ? <p role="alert" style={{ ...dim, color: 'var(--bad)' }}>{error}</p> : null}
        </div>
      </Bare>
    );
  }

  if (state.open || state.signed_in) return <>{children}</>;

  return (
    <Bare>
      <div style={box}>
        <h1 style={{ margin: 0, fontSize: 22 }}>Sign in to Marcarr</h1>
        <p style={dim}>Paste the admin key. Lost it? Run <span className="mono">marcarr admin-key</span> on the server (Docker: <span className="mono">docker exec -it &lt;container&gt; marcarr admin-key</span>) for a new one.</p>
        <input type="password" className="inp mono" placeholder="mk_…" aria-label="Admin key" value={input} autoFocus onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') login(); }} />
        <div><button type="button" className="btn pri" disabled={busy || !input.trim()} onClick={login}>Sign in</button></div>
        {error ? <p role="alert" style={{ ...dim, color: 'var(--bad)' }}>{error}</p> : null}
      </div>
    </Bare>
  );
}
