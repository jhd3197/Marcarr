import type { ReactNode } from 'react';

function fieldClassName(disabled?: boolean, readOnly?: boolean, className?: string) {
  return [
    'msk-field',
    disabled ? 'is-disabled' : '',
    readOnly ? 'is-readonly' : '',
    className || '',
  ].filter(Boolean).join(' ');
}

export function Field({
  label,
  htmlFor,
  children,
  top,
  hint,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  htmlFor?: string;
  children: ReactNode;
  top?: boolean;
  hint?: ReactNode;
  disabled?: boolean;
  readOnly?: boolean;
}) {
  return (
    <div className={fieldClassName(disabled, readOnly)} style={top ? { alignItems: 'flex-start' } : undefined}>
      {htmlFor ? (
        <label className="msk-label" htmlFor={htmlFor}>{label}</label>
      ) : (
        <span className="msk-label" style={top ? { paddingTop: 5 } : undefined}>{label}</span>
      )}
      <div className="msk-control">
        {children}
        {hint ? <span className="msk-hint">{hint}</span> : null}
      </div>
    </div>
  );
}

export function SettingsSection({
  id,
  title,
  children,
  actions,
}: {
  id: string;
  title: string;
  children: ReactNode;
  actions?: ReactNode;
}) {
  const heading = `s-${id}`;
  return (
    <section className="msk-section" aria-labelledby={heading}>
      <div className="msk-sh" style={actions ? { display: 'flex', alignItems: 'center', gap: 12 } : undefined}>
        <h2 id={heading} style={{ flex: 1, margin: 0, font: 'inherit' }}>{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function SettingsCard({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={className ? `msk-card ${className}` : 'msk-card'}>{children}</div>;
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: [T, string][];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="msk-seg" role="group" aria-label={label}>
      {options.map(([k, name]) => (
        <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}>{name}</button>
      ))}
    </div>
  );
}

export function RestartBadge({ label = 'Restart required' }: { label?: string }) {
  return <span className="msk-badge">{label}</span>;
}
