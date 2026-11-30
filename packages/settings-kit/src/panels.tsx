import { useState, type ReactNode } from 'react';
import { Field, SettingsCard, SettingsSection } from './Field.js';
import { SecretField, UrlField } from './fields.js';
import type { ApiKeyRow, ModuleRow, ModuleRunStatus, ScopeOption, TestConnectionResult } from './types.js';

const PILL: Record<ModuleRunStatus, string> = {
  effective: 'msk-pill msk-pill-effective',
  on: 'msk-pill msk-pill-on',
  pending: 'msk-pill msk-pill-pending',
  blocked: 'msk-pill msk-pill-blocked',
  degraded: 'msk-pill msk-pill-degraded',
  off: 'msk-pill msk-pill-off',
};

const PILL_LABEL: Record<ModuleRunStatus, string> = {
  effective: 'Effective',
  on: 'On',
  pending: 'Pending',
  blocked: 'Blocked',
  degraded: 'Degraded',
  off: 'Off',
};

export function ModuleStatusRow({ name, label, status, reason }: ModuleRow) {
  return (
    <div className="msk-field">
      <span className="msk-label msk-mono" style={{ fontWeight: 500 }}>{label || name}</span>
      <div className="msk-control">
        <span className={PILL[status]}>{PILL_LABEL[status]}</span>
        {reason ? <span className="msk-hint">{reason}</span> : null}
      </div>
    </div>
  );
}

export function AuthPanel({
  adminSet = false,
  adminFromEnv = false,
  onRenewAdminKey,
  keys = [],
  scopeOptions = [],
  onCreateKey,
  onRevokeKey,
  description,
  hint,
  adminHint,
  extra,
  children,
}: {
  adminSet?: boolean;
  adminFromEnv?: boolean;
  /** Returns the new key, which is shown once. */
  onRenewAdminKey?: () => Promise<string>;
  keys?: ApiKeyRow[];
  scopeOptions?: ScopeOption[];
  onCreateKey?: (name: string, scopes: string[]) => Promise<{ key: string; id: string }>;
  onRevokeKey?: (id: string) => Promise<void>;
  description?: ReactNode;
  /** Extra hint under the description, or as the description when that is omitted. */
  hint?: ReactNode;
  /** Hint on the admin-key row. */
  adminHint?: ReactNode;
  /** App-specific rows rendered inside the section, after the key list. */
  extra?: ReactNode;
  children?: ReactNode;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [adminKey, setAdminKey] = useState<string | null>(null);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const renew = async () => {
    if (!onRenewAdminKey) return;
    if (!window.confirm('Make a new admin key? The old one stops working and every other signed-in browser is signed out.')) return;
    setBusy('admin');
    setError(null);
    try {
      setAdminKey(await onRenewAdminKey());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const create = async () => {
    if (!onCreateKey) return;
    setBusy('create');
    setError(null);
    try {
      const r = await onCreateKey(name.trim() || 'App key', scopes);
      setNewKey(r.key);
      setName('');
      setScopes([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <SettingsSection id="access" title="Access">
      {description ? <p className="msk-hint">{description}</p> : null}
      {hint ? <p className="msk-hint">{hint}</p> : null}
      <Field label="Admin key" hint={adminHint}>
        <span className="msk-hint">
          {adminSet ? 'An admin key is set.' : 'No admin key yet.'}
          {adminFromEnv ? ' It is also set by the environment.' : ''}
        </span>
        {onRenewAdminKey ? (
          <button type="button" className="msk-btn msk-sm" disabled={busy === 'admin'} onClick={() => void renew()}>
            {busy === 'admin' ? 'Working…' : 'New admin key'}
          </button>
        ) : null}
      </Field>
      {adminKey ? (
        <Field label="New admin key">
          <span className="msk-mono" style={{ flex: '1 1 280px', minWidth: 0, overflowWrap: 'anywhere', userSelect: 'all' }}>{adminKey}</span>
          <button type="button" className="msk-btn msk-sm msk-pri" onClick={() => void navigator.clipboard.writeText(adminKey)}>Copy key</button>
          <span style={{ flex: '1 1 100%', fontSize: 12.5, color: 'var(--warn)', fontWeight: 600 }}>Shown only now. The old one no longer works.</span>
        </Field>
      ) : null}
      {onCreateKey ? (
        <SettingsCard>
          <Field label="New app key" htmlFor="msk-key-name">
            <input id="msk-key-name" className="msk-input" value={name} placeholder="Name" onChange={(e) => setName(e.target.value)} style={{ flex: '1 1 160px', width: 'auto' }} />
            {scopeOptions.map((s) => (
              <label key={s.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                <input
                  type="checkbox"
                  checked={scopes.includes(s.id)}
                  onChange={(e) => setScopes((cur) => e.target.checked ? [...cur, s.id] : cur.filter((x) => x !== s.id))}
                />
                {s.label}
              </label>
            ))}
            <button type="button" className="msk-btn msk-sm" disabled={busy === 'create'} onClick={() => void create()}>
              {busy === 'create' ? 'Creating…' : 'Create key'}
            </button>
          </Field>
          {newKey ? (
            <Field label="New app key">
              <span className="msk-mono" style={{ flex: '1 1 280px', minWidth: 0, overflowWrap: 'anywhere', userSelect: 'all' }}>{newKey}</span>
              <button type="button" className="msk-btn msk-sm msk-pri" onClick={() => void navigator.clipboard.writeText(newKey)}>Copy key</button>
              <span style={{ flex: '1 1 100%', fontSize: 12.5, color: 'var(--warn)', fontWeight: 600 }}>Shown only now.</span>
            </Field>
          ) : null}
        </SettingsCard>
      ) : null}
      {keys.map((k) => (
        <Field key={k.id} label={k.name}>
          <span className="msk-hint">
            {k.scopes?.length ? k.scopes.join(', ') : 'No scopes listed'}
            {k.lastUsed ? ` · last used ${k.lastUsed}` : ''}
          </span>
          {onRevokeKey ? (
            <button
              type="button"
              className="msk-btn msk-sm"
              disabled={busy === k.id}
              onClick={() => {
                if (!window.confirm(`Revoke “${k.name}”?`)) return;
                setBusy(k.id);
                void onRevokeKey(k.id).catch((e) => setError(e instanceof Error ? e.message : String(e))).finally(() => setBusy(null));
              }}
            >
              Revoke
            </button>
          ) : null}
        </Field>
      ))}
      {error ? <p style={{ color: 'var(--bad)', fontSize: 13 }}>{error}</p> : null}
      {extra}
      {children}
    </SettingsSection>
  );
}

export function MarcarrConnectionPanel({
  url,
  apiKey,
  registerKey,
  onChange,
  onTest,
  testing = false,
  result,
  status,
  modules = [],
  reset = 0,
  extra,
  children,
  disabled,
  readOnly,
  urlDisabled,
  urlReadOnly,
  apiKeyDisabled,
  apiKeyReadOnly,
  registerKeyDisabled,
  registerKeyReadOnly,
}: {
  url: string;
  apiKey: string;
  registerKey?: string;
  onChange: (patch: { url?: string; apiKey?: string; registerKey?: string }) => void;
  onTest?: () => void | Promise<void>;
  testing?: boolean;
  result?: TestConnectionResult | null;
  status?: ReactNode;
  modules?: ModuleRow[];
  reset?: number;
  /** App-specific fields (register toggle, app address, timeout) rendered inside the section. */
  extra?: ReactNode;
  children?: ReactNode;
  /** Disable every built-in field (URL, API key, register key, and Test). */
  disabled?: boolean;
  /** Make every built-in field read-only. */
  readOnly?: boolean;
  /** Per-field overrides, combined with the panel-level flags (either one disables). */
  urlDisabled?: boolean;
  urlReadOnly?: boolean;
  apiKeyDisabled?: boolean;
  apiKeyReadOnly?: boolean;
  registerKeyDisabled?: boolean;
  registerKeyReadOnly?: boolean;
}) {
  return (
    <SettingsSection id="marcarr" title="Marcarr">
      <UrlField
        label="URL"
        id="msk-marcarr-url"
        value={url}
        placeholder="http://127.0.0.1:7470"
        onChange={(v) => onChange({ url: v })}
        onTest={onTest}
        testing={testing}
        result={result}
        disabled={disabled || urlDisabled}
        readOnly={readOnly || urlReadOnly}
      />
      <SecretField
        label="API key"
        id="msk-marcarr-key"
        value={apiKey}
        reset={reset}
        onChange={(v) => onChange({ apiKey: v })}
        disabled={disabled || apiKeyDisabled}
        readOnly={readOnly || apiKeyReadOnly}
      />
      {registerKey !== undefined ? (
        <SecretField
          label="Register key"
          id="msk-marcarr-register"
          value={registerKey}
          reset={reset}
          onChange={(v) => onChange({ registerKey: v })}
          hint="Optional. A key with only the apps:register scope. Blank uses the API key."
          disabled={disabled || registerKeyDisabled}
          readOnly={readOnly || registerKeyReadOnly}
        />
      ) : null}
      {status ? <Field label="Status">{typeof status === 'string' ? <span className="msk-hint">{status}</span> : status}</Field> : null}
      {modules.map((m) => <ModuleStatusRow key={m.name} {...m} />)}
      {extra}
      {children}
    </SettingsSection>
  );
}
