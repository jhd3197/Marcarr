import { useState, type AnchorHTMLAttributes, type MouseEvent, type ReactNode } from 'react';
import { ConfirmDialog } from './dialogs.js';
import { Field, SettingsCard, SettingsSection } from './Field.js';
import { humanLabel, PathField, SecretField, UrlField, type UrlTestFn } from './fields.js';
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
  const [pending, setPending] = useState<null | { kind: 'admin' } | { kind: 'revoke'; id: string; name: string }>(null);

  const renew = async () => {
    if (!onRenewAdminKey) return;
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
          <button type="button" className="msk-btn msk-sm" disabled={busy === 'admin'} onClick={() => setPending({ kind: 'admin' })}>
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
              onClick={() => setPending({ kind: 'revoke', id: k.id, name: k.name })}
            >
              Revoke
            </button>
          ) : null}
        </Field>
      ))}
      {error ? <p style={{ color: 'var(--bad)', fontSize: 13 }}>{error}</p> : null}
      {extra}
      {children}
      <ConfirmDialog
        open={pending?.kind === 'admin'}
        title="Make a new admin key?"
        message="The old one stops working and every other signed-in browser is signed out."
        confirmLabel="Make new key"
        cancelLabel="Cancel"
        danger
        onCancel={() => setPending(null)}
        onConfirm={() => { setPending(null); void renew(); }}
      />
      <ConfirmDialog
        open={pending?.kind === 'revoke'}
        title={pending?.kind === 'revoke' ? `Revoke “${pending.name}”?` : 'Revoke this key?'}
        confirmLabel="Revoke"
        cancelLabel="Cancel"
        danger
        onCancel={() => setPending(null)}
        onConfirm={() => {
          if (pending?.kind !== 'revoke' || !onRevokeKey) { setPending(null); return; }
          const { id } = pending;
          setPending(null);
          setBusy(id);
          void onRevokeKey(id).catch((e) => setError(e instanceof Error ? e.message : String(e))).finally(() => setBusy(null));
        }}
      />
    </SettingsSection>
  );
}

export function MarcarrConnectionPanel({
  url,
  apiKey,
  registerKey,
  onChange,
  onTest,
  testing,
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
  hint,
  urlHint,
  apiKeyHint,
  registerKeyHint,
  urlLabel = 'URL',
  apiKeyLabel = 'API key',
  registerKeyLabel = 'Register key',
}: {
  url: string;
  apiKey: string;
  registerKey?: string;
  onChange: (patch: { url?: string; apiKey?: string; registerKey?: string }) => void;
  onTest?: UrlTestFn;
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
  /** Hint under the URL field, or under every unset per-field hint. */
  hint?: ReactNode;
  urlHint?: ReactNode;
  apiKeyHint?: ReactNode;
  registerKeyHint?: ReactNode;
  /** Row labels. Defaults are URL, API key, and Register key. */
  urlLabel?: ReactNode;
  apiKeyLabel?: ReactNode;
  registerKeyLabel?: ReactNode;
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
        label={urlLabel}
        aria-label={humanLabel(urlLabel, 'URL')}
        id="msk-marcarr-url"
        value={url}
        placeholder="http://127.0.0.1:7470"
        onChange={(v) => onChange({ url: v })}
        hint={urlHint ?? hint}
        onTest={onTest}
        testing={testing}
        result={result}
        relatedKey={apiKey}
        disabled={disabled || urlDisabled}
        readOnly={readOnly || urlReadOnly}
      />
      <SecretField
        label={apiKeyLabel}
        aria-label={humanLabel(apiKeyLabel, 'API key')}
        id="msk-marcarr-key"
        value={apiKey}
        reset={reset}
        hint={apiKeyHint}
        onChange={(v) => onChange({ apiKey: v })}
        disabled={disabled || apiKeyDisabled}
        readOnly={readOnly || apiKeyReadOnly}
      />
      {registerKey !== undefined ? (
        <SecretField
          label={registerKeyLabel}
          aria-label={humanLabel(registerKeyLabel, 'Register key')}
          id="msk-marcarr-register"
          value={registerKey}
          reset={reset}
          onChange={(v) => onChange({ registerKey: v })}
          hint={registerKeyHint ?? 'Optional. A key with only the apps:register scope. Blank uses the API key.'}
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

export type AboutLink = {
  label: string;
  href: string;
  /** Fires on click; the link still navigates unless the handler calls preventDefault. */
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void;
} & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href' | 'children'>;

export type AboutPanelProps = {
  version: ReactNode;
  /** Extra text on the Version row (for example “This is the version that’s running.”). */
  versionHint?: ReactNode;
  /**
   * Optional Uptime row, rendered after Version and before Updates.
   * Omit it when the app has no uptime / started-at value.
   */
  uptime?: ReactNode;
  /** Extra text on the Uptime row. */
  uptimeHint?: ReactNode;
  /** Status or notes on the Updates row, next to Check. */
  updates?: ReactNode;
  /** Extra text on the Updates row (for example when the last check ran). */
  updatesHint?: ReactNode;
  /** Called when Check is clicked. Prefer this when the app has an updates API. */
  onCheckUpdates?: () => void | Promise<void>;
  /** If `onCheckUpdates` is omitted, Check is a link to this URL (for example GitHub Releases). */
  updatesHref?: string;
  checkingUpdates?: boolean;
  checkLabel?: string;
  dataFolder: string;
  onCopyDataFolder?: (value: string) => void;
  /** Custom Logs row content (Open / Download buttons, a path, and so on). */
  logs?: ReactNode;
  logsPath?: string;
  onCopyLogs?: (value: string) => void;
  links?: AboutLink[];
  /** Extra text or buttons on the Links / Support row. */
  support?: ReactNode;
  extra?: ReactNode;
  children?: ReactNode;
};

/**
 * The one About layout for Marcarr, FansCut, and Doblarr: Version, optional
 * Uptime, Updates (with a Check button), Data folder, Logs, and Links /
 * Support, in that order.
 */
export function AboutPanel({
  version,
  versionHint,
  uptime,
  uptimeHint,
  updates,
  updatesHint,
  onCheckUpdates,
  updatesHref,
  checkingUpdates = false,
  checkLabel = 'Check',
  dataFolder,
  onCopyDataFolder,
  logs,
  logsPath,
  onCopyLogs,
  links = [],
  support,
  extra,
  children,
}: AboutPanelProps) {
  const check = onCheckUpdates ? (
    <button type="button" className="msk-btn msk-sm" disabled={checkingUpdates} onClick={() => void onCheckUpdates()}>
      {checkingUpdates ? 'Checking…' : checkLabel}
    </button>
  ) : updatesHref ? (
    <a href={updatesHref} target="_blank" rel="noreferrer" className="msk-btn msk-sm">{checkLabel}</a>
  ) : null;

  const showLogs = logs != null || logsPath != null;
  const showLinks = links.length > 0 || support;

  const logsRow = logsPath != null && logs == null ? (
    <PathField label="Logs" value={logsPath} onCopy={onCopyLogs} />
  ) : showLogs ? (
    <Field label="Logs">
      {logsPath != null ? <span className="msk-mono" style={{ overflowWrap: 'anywhere' }}>{logsPath}</span> : null}
      {logsPath != null && onCopyLogs ? (
        <button type="button" className="msk-btn msk-sm" onClick={() => onCopyLogs(logsPath)}>Copy path</button>
      ) : null}
      {logs}
    </Field>
  ) : null;

  return (
    <SettingsSection id="about" title="About">
      <Field label="Version">
        {typeof version === 'string' || typeof version === 'number'
          ? <span className="msk-mono">{version}</span>
          : version}
        {versionHint ? <span className="msk-hint">{versionHint}</span> : null}
      </Field>
      {uptime != null && uptime !== '' ? (
        <Field label="Uptime">
          {typeof uptime === 'string' || typeof uptime === 'number'
            ? <span className="msk-mono">{uptime}</span>
            : uptime}
          {uptimeHint ? <span className="msk-hint">{uptimeHint}</span> : null}
        </Field>
      ) : null}
      <Field label="Updates">
        {updates}
        {check}
        {updatesHint ? <span className="msk-hint">{updatesHint}</span> : null}
      </Field>
      <PathField label="Data folder" value={dataFolder} onCopy={onCopyDataFolder} />
      {logsRow}
      {showLinks ? (
        <Field label="Links">
          {links.map((l) => {
            const { label, href, onClick, className, ...rest } = l;
            return (
              <a
                key={`${label}:${href}`}
                href={href}
                target="_blank"
                rel="noreferrer"
                className={['msk-btn', 'msk-sm', className].filter(Boolean).join(' ')}
                onClick={onClick}
                {...rest}
              >{label}</a>
            );
          })}
          {support}
        </Field>
      ) : null}
      {extra}
      {children}
    </SettingsSection>
  );
}
