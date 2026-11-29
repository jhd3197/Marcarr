import { useEffect, useId, useState, type ReactNode } from 'react';
import { Field } from './Field.js';
import type { TestConnectionResult } from './types.js';

const MASK = /^•+$/;

export function TextField({
  label,
  value,
  onChange,
  id,
  placeholder,
  mono,
  type = 'text',
  hint,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  mono?: boolean;
  type?: 'text' | 'password' | 'email';
  hint?: ReactNode;
}) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint}>
      <input
        id={inputId}
        type={type}
        className={mono ? 'msk-input msk-mono' : 'msk-input'}
        value={value}
        placeholder={placeholder}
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
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  /** Bump when the draft is reloaded or discarded so the editor closes. */
  reset?: number;
  hint?: ReactNode;
}) {
  const auto = useId();
  const inputId = id || auto;
  const [editing, setEditing] = useState(false);
  useEffect(() => setEditing(false), [reset]);
  const masked = !value || MASK.test(value);
  return (
    <Field label={label} htmlFor={editing || !masked ? inputId : undefined} hint={hint}>
      {!editing && masked ? (
        <>
          <span className="msk-mask">{value ? '••••••••••••••••' : <span style={{ letterSpacing: 0, color: 'var(--faint)' }}>Not set</span>}</span>
          <button type="button" className="msk-btn msk-sm" onClick={() => { setEditing(true); onChange(''); }}>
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
}: {
  label: ReactNode;
  value: number | '';
  onChange: (v: number | '') => void;
  id?: string;
  min?: number;
  max?: number;
  step?: number;
  hint?: ReactNode;
}) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint}>
      <input
        id={inputId}
        type="number"
        className="msk-input msk-mono"
        value={value}
        min={min}
        max={max}
        step={step}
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

export function ToggleField({
  label,
  on,
  onChange,
  description,
}: {
  label: string;
  on: boolean;
  onChange: (v: boolean) => void;
  description?: ReactNode;
}) {
  return (
    <Field label={label}>
      <button type="button" className="msk-toggle" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)}>
        <i />
      </button>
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
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  id?: string;
  hint?: ReactNode;
  mono?: boolean;
}) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint}>
      <select
        id={inputId}
        className={mono ? 'msk-select msk-mono' : 'msk-select'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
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
}: {
  label: ReactNode;
  value: string;
  onChange?: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  onCopy?: (value: string) => void;
}) {
  const auto = useId();
  const inputId = id || auto;
  const readOnly = !onChange;
  return (
    <Field label={label} htmlFor={readOnly ? undefined : inputId} hint={hint}>
      {readOnly ? (
        <span className="msk-mono" style={{ overflowWrap: 'anywhere' }}>{value}</span>
      ) : (
        <input
          id={inputId}
          type="text"
          className="msk-input msk-mono"
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {onCopy ? (
        <button type="button" className="msk-btn msk-sm" onClick={() => onCopy(value)}>Copy path</button>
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
}) {
  const auto = useId();
  const inputId = id || auto;
  return (
    <Field label={label} htmlFor={inputId} hint={hint}>
      <input
        id={inputId}
        type="url"
        className="msk-input msk-mono"
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        style={{ flex: '1 1 240px', width: 'auto' }}
      />
      {onTest ? (
        <button type="button" className="msk-btn msk-sm" disabled={testing} onClick={() => void onTest()}>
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
