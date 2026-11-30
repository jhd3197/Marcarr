// Settings > Connected apps > Registered apps: what each app told Marcarr about itself
// (POST /apps/register, or a package installed with Marcarr). Read-only: an app keeps
// it current with its heartbeat. Below it, the modules apps need: a costly one (tags)
// waits for one click here, unless "Allow without asking" is on.
import { useState } from 'react';
import { ConfirmDialog } from '@marcarr/settings-kit';
import { api } from '../../api/client';
import type { ModuleInfo, RegisteredApp } from '../../api/types';
import { css, Empty, ErrorBox, Loading, Switch } from '../../components/kit';
import { useApi } from '../../lib/hooks';
import { useToast } from '../../lib/toast';
import { ago, errText } from './util';

const pill = 'font-size:11px;padding:2px 7px;border-radius:10px;border:1px solid var(--border);color:var(--dim)';

function where(a: RegisteredApp): string {
  if (a.source === 'entry_point') return 'Installed with Marcarr';
  return a.base_url ? a.base_url : 'Over HTTP';
}

const STATE: Record<ModuleInfo['state'], string> = {
  on: 'On', off: 'Off', forced_off: 'Off in Settings', needs_approval: 'Needs your OK', unavailable: 'Cannot run', blocked: 'Blocked',
};


function BackfillBar() {
  const toast = useToast();
  const bf = useApi(() => api.backfill(), []);
  const [busy, setBusy] = useState(false);
  const toggle = async () => {
    if (!bf.data || busy) return;
    setBusy(true);
    try { bf.set(await (bf.data.paused ? api.resumeBackfill() : api.pauseBackfill())); }
    catch (e) { toast(errText(e), true); }
    setBusy(false);
  };
  if (bf.error) return <ErrorBox error={bf.error} retry={bf.reload} />;
  if (!bf.data) return null;
  const d = bf.data;
  let note = 'Catch-up for modules an app needs. Films you start with Analyse always go first.';
  if (d.paused) note = 'Catch-up is paused. Films you start with Analyse still run.';
  else if (!d.in_window) note = `Catch-up waits until ${d.window_start}. Films you start still run.`;
  else if (d.queued || d.running) note = `${d.running} running, ${d.queued} waiting. Films you start still go first.`;
  return (
    <div className="fr" style={{ marginTop: 16 }}>
      <span className="fl">Catch-up</span>
      <div className="fc">
        <Switch on={!d.paused} label={d.paused ? 'Resume catch-up' : 'Pause catch-up'} onChange={() => { if (!busy) void toggle(); }} />
        <span style={{ fontSize: 12.5, color: 'var(--dim)' }}>{note} How many at once, priority and hours are in Settings &gt; Analysis.</span>
      </div>
    </div>
  );
}

function Modules({ reloadApps }: { reloadApps: () => void }) {
  const toast = useToast();
  const mods = useApi(() => api.modules(), []);
  const settings = useApi(() => api.settings(), []);
  const [busy, setBusy] = useState('');
  const [pending, setPending] = useState<null | { kind: 'allow'; module: ModuleInfo; app: string } | { kind: 'auto' }>(null);
  const asked = (mods.data || []).filter((m) => m.requested_by.length || m.approved_for.length);
  const auto = !!settings.data?.apps?.auto_approve_costly;

  const allow = async (m: ModuleInfo, app: string, on: boolean) => {
    setBusy(m.module + app);
    try { await api.approveModule(m.module, app, on); mods.reload(); reloadApps(); } catch (e) { toast(errText(e), true); }
    setBusy('');
  };
  const setAuto = async (on: boolean) => {
    setBusy('auto');
    try {
      const apps = settings.data?.apps;
      await api.saveSettings({ apps: { auto_approve_costly: on, approved: apps?.approved || {}, backfill_at_once: apps?.backfill_at_once ?? 1, backfill_low_priority: apps?.backfill_low_priority ?? true, backfill_window_start: apps?.backfill_window_start ?? '', backfill_window_end: apps?.backfill_window_end ?? '' } });
      settings.reload(); mods.reload();
    } catch (e) { toast(errText(e), true); }
    setBusy('');
  };

  if (mods.error) return <ErrorBox error={mods.error} retry={mods.reload} />;
  if (!mods.data) return null;
  return (
    <div style={{ marginTop: 16 }}>
      <h3 style={{ fontSize: 13, margin: '0 0 6px', color: 'var(--dim)', fontWeight: 600 }}>What apps turn on</h3>
      {!asked.length ? <p style={{ color: 'var(--faint)', fontSize: 12.5, margin: '0 0 8px' }}>No app needs a module yet.</p> : null}
      {asked.map((m) => (
        <div key={m.module} className="fr">
          <span className="fl mono">{m.module}</span>
          <div className="fc">
            <span style={css(pill + (m.state === 'on' ? ';color:var(--ok)' : m.state === 'needs_approval' || m.state === 'unavailable' || m.state === 'blocked' ? ';color:var(--warn)' : ''))}>{STATE[m.state]}</span>
            <span style={{ flex: '1 1 200px', fontSize: 12.5, color: 'var(--dim)' }}>{m.detail || (m.requested_by.length ? 'Needed by ' + m.requested_by.join(', ') : '')}</span>
            {m.waiting_for_approval.map((a) => (
              <button key={a} type="button" className="btn sm" disabled={busy === m.module + a} onClick={() => setPending({ kind: 'allow', module: m, app: a })}>Allow for {a}</button>
            ))}
            {m.approved_for.map((a) => (
              <button key={a} type="button" className="btn sm" disabled={busy === m.module + a} onClick={() => allow(m, a, false)}>Stop for {a}</button>
            ))}
          </div>
        </div>
      ))}
      <div className="fr">
        <span className="fl">Allow without asking</span>
        <div className="fc">
          <Switch on={auto} label="Let apps turn on modules that cost AI money without asking" onChange={(v) => { if (busy === 'auto') return; if (v) setPending({ kind: 'auto' }); else void setAuto(false); }} />
          <span style={{ fontSize: 12.5, color: 'var(--dim)' }}>Modules that cost AI money (tags) turn on for any app. Off: each app waits for your OK. Free modules always turn on; turning a step off in Settings &gt; Analysis wins over every app.</span>
        </div>
      </div>
      <ConfirmDialog
        open={pending?.kind === 'allow'}
        title={pending?.kind === 'allow' ? `Let ${pending.app} turn on ${pending.module.module}?` : 'Allow this module?'}
        message="It uses your AI model and costs money, up to the monthly limit in Settings > AI."
        confirmLabel="Allow"
        danger
        onCancel={() => setPending(null)}
        onConfirm={() => {
          if (pending?.kind !== 'allow') { setPending(null); return; }
          const { module, app } = pending;
          setPending(null);
          void allow(module, app, true);
        }}
      />
      <ConfirmDialog
        open={pending?.kind === 'auto'}
        title="Let every app turn on modules that cost AI money, without asking?"
        message="The monthly AI limit still applies."
        confirmLabel="Allow without asking"
        danger
        onCancel={() => setPending(null)}
        onConfirm={() => { setPending(null); void setAuto(true); }}
      />
    </div>
  );
}

export function Registered() {
  const apps = useApi(() => api.registeredApps(), []);
  return (
    <section aria-labelledby="s-registered" style={{ marginTop: 28 }}>
      <h2 id="s-registered" className="sh">Registered apps</h2>
      <p style={{ color: 'var(--dim)', fontSize: 13, margin: '0 0 8px' }}>
        Apps say which analysis they need when they start, and again every few hours. One not heard from for 7 days shows as stale.
      </p>
      {apps.loading && !apps.data ? <Loading /> : apps.error ? <ErrorBox error={apps.error} retry={apps.reload} /> : null}
      {apps.data && !apps.data.length ? <Empty>No app has registered yet. FansCut and Doblarr do when they start with a key that has the apps:register scope.</Empty> : null}
      {(apps.data || []).map((a) => (
        <div key={a.name} className="fr">
          <span className="fl" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {a.name}
            {a.version ? <span className="mono" style={{ fontSize: 12, color: 'var(--dim)' }}>{a.version}</span> : null}
          </span>
          <div className="fc">
            <span style={css(pill + (a.status === 'active' ? ';color:var(--ok)' : ';color:var(--warn)'))}>{a.status === 'active' ? 'Active' : 'Stale'}</span>
            <span style={{ flex: '1 1 160px', fontSize: 12.5, color: 'var(--dim)', overflowWrap: 'anywhere' }}>{where(a)}</span>
            <span style={{ display: 'inline-flex', flexWrap: 'wrap', gap: 4 }} aria-label="Needs">
              {a.needs.length ? a.needs.map((m) => <span key={m} className="mono" style={css(pill)}>{m}</span>) : <span style={{ fontSize: 12.5, color: 'var(--faint)' }}>Needs nothing</span>}
            </span>
            <span style={{ flex: '0 1 130px', fontSize: 12.5, color: 'var(--dim)' }}>{a.source === 'entry_point' ? '' : 'Seen ' + ago(a.last_seen)}</span>
          </div>
        </div>
      ))}
      {apps.data && apps.data.length ? <Modules reloadApps={apps.reload} /> : null}
      <BackfillBar />
    </section>
  );
}
