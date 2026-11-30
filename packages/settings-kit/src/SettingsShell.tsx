import { RestartBadge } from './Field.js';
import type { SettingsShellProps } from './types.js';

export function SettingsShell({
  title = 'Settings',
  sections,
  active,
  onSelect,
  dirty,
  saving = false,
  onSave,
  onDiscard,
  restartRequired = false,
  restartLabel = 'Restart required',
  error,
  children,
  className,
}: SettingsShellProps) {
  const current = sections.some((s) => s.id === active) ? active : sections[0]?.id;
  return (
    <div className={className ? `msk-page ${className}` : 'msk-page'}>
      <header className="msk-header">
        <h1>{title}</h1>
        {restartRequired ? <RestartBadge label={restartLabel} /> : null}
      </header>
      {error ? <div className="msk-error" role="alert">{error}</div> : null}
      <div className="msk-body">
        <nav className="msk-nav" aria-label="Settings">
          {sections.map((s) => (
            <button
              key={s.id}
              type="button"
              aria-current={s.id === current ? 'page' : undefined}
              onClick={() => onSelect(s.id)}
            >
              {s.label}
            </button>
          ))}
        </nav>
        <div className="msk-main">{children}</div>
      </div>
      <div className="msk-save" role="status">
        {dirty ? (
          <span className="msk-save-dirty">Unsaved changes</span>
        ) : (
          <span className="msk-hint">All changes saved</span>
        )}
        <span style={{ flex: 1 }} />
        {dirty ? (
          <button type="button" className="msk-btn" onClick={onDiscard} disabled={saving}>Discard</button>
        ) : null}
        <button
          type="button"
          className={dirty ? 'msk-btn msk-pri' : 'msk-btn'}
          onClick={onSave}
          disabled={saving || !dirty}
        >
          {saving ? 'Saving…' : dirty ? 'Save changes' : 'Saved'}
        </button>
      </div>
    </div>
  );
}
