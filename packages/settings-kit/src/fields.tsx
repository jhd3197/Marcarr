import { useEffect, useId, useState, type ReactNode } from 'react';
import { Field } from './Field.js';
import type { TestConnectionResult } from './types.js';

const MASK = /^•+$/;

type FieldState = {
  disabled?: boolean;
  readOnly?: boolean;
};

export function TextField({
  label,
  value,
  onChange,
  id,
  placeholder,
  mono,
  type = 'text',
  hint,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  mono?: boolean;
  type?: 'text' | 'password' | 'email';
  hint?: ReactNode;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type={type}
        className={mono ? 'msk-input msk-mono' : 'msk-input'}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        readOnly={readOnly}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  );
}

/** A masked secret: dots and Change, or a password box once Change is pressed. */
export function SecretField({
  label,
  value,
  onChange,
  id,
  reset = 0,
  hint,
  disabled,
  readOnly,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  /** Bump when the draft is reloaded or discarded so the editor closes. */
  reset?: number;
  hint?: ReactNode;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const [editing, setEditing] = useState(false);
  useEffect(() => setEditing(false), [reset]);
  const masked = !value || MASK.test(value);
  const locked = !!(disabled || readOnly);
  return (
    <Field label={label} htmlFor={editing || !masked ? inputId : undefined} hint={hint} disabled={disabled} readOnly={readOnly}>
      {!editing && masked ? (
        <>
          <span className="msk-mask">{value ? '••••••••••••••••' : <span style={{ letterSpacing: 0, color: 'var(--faint)' }}>Not set</span>}</span>
          <button
            type="button"
            className="msk-btn msk-sm"
            disabled={locked}
            onClick={() => { if (locked) return; setEditing(true); onChange(''); }}
          >
            {value ? 'Change' : 'Set'}
          </button>
        </>
      ) : (
        <input
          id={inputId}
          type="password"
          className="msk-input msk-mono"
          aria-label={label}
          autoFocus={editing}
          placeholder="Paste it here"
          value={value}
          disabled={disabled}
          readOnly={readOnly}
          onChange={(e) => onChange(e.target.value)}
          style={{ flex: '1 1 240px', width: 'auto' }}
        />
      )}
    </Field>
  );
}

export function NumberField({
  label,
  value,
  onChange,
  id,
  min,
  max,
  step,
  hint,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  value: number | '';
  onChange: (v: number | '') => void;
  id?: string;
  min?: number;
  max?: number;
  step?: number;
  hint?: ReactNode;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type="number"
        className="msk-input msk-mono"
        value={value}
        min={min}
        max={max}
        step={step}
        disabled={disabled}
        readOnly={readOnly}
        onChange={(e) => {
          const raw = e.target.value;
          if (raw === '') onChange('');
          else {
            const n = Number(raw);
            onChange(Number.isFinite(n) ? n : '');
          }
        }}
        style={{ width: 120, flex: '0 0 120px' }}
      />
    </Field>
  );
}

type ToggleSwitchBase = {
  on: boolean;
  onChange?: (v: boolean) => void;
  disabled?: boolean;
  readOnly?: boolean;
};

export type ToggleSwitchProps =
  | (ToggleSwitchBase & { label: string; 'aria-label'?: string })
  | (ToggleSwitchBase & { label?: string; 'aria-label': string });

/** The kit switch with no label column, for inline use inside another row. */
export function ToggleSwitch({
  on,
  onChange,
  disabled,
  readOnly,
  label,
  'aria-label': ariaLabel,
}: ToggleSwitchProps) {
  const name = ariaLabel || label;
  const locked = !!(disabled || readOnly);
  return (
    <button
      type="button"
      className="msk-toggle"
      role="switch"
      aria-checked={on}
      aria-label={name}
      aria-readonly={readOnly || undefined}
      disabled={disabled}
      onClick={() => { if (locked) return; onChange?.(!on); }}
    >
      <i />
    </button>
  );
}

export function ToggleField({
  label,
  on,
  onChange,
  description,
  disabled,
  readOnly,
  inline,
  'aria-label': ariaLabel,
}: {
  label?: string;
  on: boolean;
  onChange: (v: boolean) => void;
  description?: ReactNode;
  inline?: boolean;
  'aria-label'?: string;
} & FieldState) {
  const name = ariaLabel || label;
  const sw = (
    <ToggleSwitch
      on={on}
      onChange={onChange}
      disabled={disabled}
      readOnly={readOnly}
      aria-label={name || 'Toggle'}
    />
  );
  if (inline) {
    return (
      <span className={['msk-toggle-inline', disabled ? 'is-disabled' : '', readOnly ? 'is-readonly' : ''].filter(Boolean).join(' ')}>
        {sw}
        {description ? <span className="msk-hint">{description}</span> : null}
      </span>
    );
  }
  return (
    <Field label={label} disabled={disabled} readOnly={readOnly}>
      {sw}
      {description ? <span className="msk-hint">{description}</span> : null}
    </Field>
  );
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  id,
  hint,
  mono,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  id?: string;
  hint?: ReactNode;
  mono?: boolean;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  // <select> has no readonly; disable interaction when either is set.
  const locked = !!(disabled || readOnly);
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <select
        id={inputId}
        className={mono ? 'msk-select msk-mono' : 'msk-select'}
        value={value}
        disabled={locked}
        aria-readonly={readOnly || undefined}
        onChange={(e) => { if (locked) return; onChange(e.target.value); }}
      >
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </Field>
  );
}

export function PathField({
  label,
  value,
  onChange,
  id,
  placeholder,
  hint,
  onCopy,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  value: string;
  onChange?: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  onCopy?: (value: string) => void;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  // No onChange remains a display-only path (existing 0.1.1 behaviour).
  const displayOnly = !onChange;
  const isReadOnly = !!readOnly || displayOnly;
  return (
    <Field label={label} htmlFor={displayOnly ? undefined : inputId} hint={hint} disabled={disabled} readOnly={isReadOnly}>
      {displayOnly ? (
        <span className="msk-mono" style={{ overflowWrap: 'anywhere' }}>{value}</span>
      ) : (
        <input
          id={inputId}
          type="text"
          className="msk-input msk-mono"
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          readOnly={readOnly}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {onCopy ? (
        <button type="button" className="msk-btn msk-sm" disabled={disabled} onClick={() => onCopy(value)}>Copy path</button>
      ) : null}
    </Field>
  );
}

export function UrlField({
  label,
  value,
  onChange,
  id,
  placeholder,
  hint,
  onTest,
  testLabel = 'Test',
  testing,
  result,
  disabled,
  readOnly,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  onTest?: () => void | Promise<void>;
  testLabel?: string;
  testing?: boolean;
  result?: TestConnectionResult | null;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type="url"
        className="msk-input msk-mono"
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        readOnly={readOnly}
        onChange={(e) => onChange(e.target.value)}
        style={{ flex: '1 1 240px', width: 'auto' }}
      />
      {onTest ? (
        <button type="button" className="msk-btn msk-sm" disabled={testing || disabled} onClick={() => void onTest()}>
          {testing ? 'Testing…' : testLabel}
        </button>
      ) : null}
      {result ? (
        <span className="msk-status" style={{ color: result.ok ? undefined : 'var(--bad)' }}>
          <span className={result.ok ? 'msk-dot msk-dot-ok' : 'msk-dot msk-dot-bad'} />
          {result.text}
        </span>
      ) : null}
    </Field>
  );
}
