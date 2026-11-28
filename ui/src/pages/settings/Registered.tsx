// Settings > Connected apps > Registered apps: what each app told Marcarr about itself
// (POST /apps/register, or a package installed with Marcarr). Read-only: an app keeps
// it current with its heartbeat.
import { api } from '../../api/client';
import type { RegisteredApp } from '../../api/types';
import { css, Empty, ErrorBox, Loading } from '../../components/kit';
import { useApi } from '../../lib/hooks';
import { ago } from './util';

const pill = 'font-size:11px;padding:2px 7px;border-radius:10px;border:1px solid var(--border);color:var(--dim)';

function where(a: RegisteredApp): string {
  if (a.source === 'entry_point') return 'Installed with Marcarr';
  return a.base_url ? a.base_url : 'Over HTTP';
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
    </section>
  );
}
