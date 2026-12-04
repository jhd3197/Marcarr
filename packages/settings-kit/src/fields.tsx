import { isValidElement, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { Field } from './Field.js';
import { isSecretMask, type TestConnectionResult, type UrlTestResult } from './types.js';

type FieldState = {
  disabled?: boolean;
  readOnly?: boolean;
};

/** Visible text for aria-label when the field label is a string, else `ariaLabel`. */
export function accessibleName(label: ReactNode, ariaLabel?: string): string | undefined {
  if (ariaLabel) return ariaLabel;
  if (typeof label === 'string' || typeof label === 'number') return String(label);
  return undefined;
}

/** First plain-text chunk in a label node (for example the human name before a config key). */
export function firstLabelText(label: ReactNode): string | undefined {
  if (label == null || typeof label === 'boolean') return undefined;
  if (typeof label === 'string' || typeof label === 'number') {
    const text = String(label).trim();
    return text || undefined;
  }
  if (Array.isArray(label)) {
    for (const child of label) {
      const text = firstLabelText(child);
      if (text) return text;
    }
    return undefined;
  }
  if (isValidElement(label)) {
    return firstLabelText((label.props as { children?: ReactNode }).children);
  }
  return undefined;
}

/** Accessible name for a row: an explicit string label, else the first text, else `fallback`. */
export function humanLabel(label: ReactNode, fallback: string): string {
  if (typeof label === 'string' || typeof label === 'number') return String(label);
  return firstLabelText(label) || fallback;
}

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
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  mono?: boolean;
  type?: 'text' | 'password' | 'email';
  hint?: ReactNode;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type={type}
        className={mono ? 'msk-input msk-mono' : 'msk-input'}
        aria-label={name}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        readOnly={readOnly}
        onChange={(e) => onChange(e.target.value)}
      />
    </Field>
  );
}

/**
 * A masked secret: dots, Change / Set, and Clear, or a password box once Change
 * is pressed. Clicking Change does not call `onChange` (the draft stays on the
 * mask until a value is typed). Clear sets the value to `""`.
 *
 * Send the draft back as: `••••` (`SECRET_MASK`) = keep the stored secret;
 * `""` = clear it; any other string = the new secret. Marcarr's
 * `ConfigBase.merge_update` follows those rules (and in a SECRET_MAPS dict
 * such as `ai.keys`, `""` removes that entry).
 */
export function SecretField({
  label,
  value,
  onChange,
  id,
  reset = 0,
  hint,
  disabled,
  readOnly,
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  /** Bump when the draft is reloaded or discarded so the editor closes. */
  reset?: number;
  hint?: ReactNode;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  const [editing, setEditing] = useState(false);
  const [local, setLocal] = useState('');
  const originRef = useRef(value);
  useEffect(() => {
    setEditing(false);
    setLocal('');
  }, [reset]);
  useEffect(() => {
    if (!editing) originRef.current = value;
  }, [value, editing]);
  const masked = !value || isSecretMask(value);
  const locked = !!(disabled || readOnly);
  const showLocal = editing && (!originRef.current || isSecretMask(originRef.current));
  const showClear = !locked && (editing ? !!(originRef.current) : !!(value));

  const beginEdit = () => {
    if (locked) return;
    originRef.current = value;
    setLocal('');
    setEditing(true);
  };

  const clear = () => {
    if (locked) return;
    setLocal('');
    setEditing(false);
    onChange('');
  };

  const cancelEdit = () => {
    if (locked) return;
    setLocal('');
    setEditing(false);
    onChange(originRef.current);
  };

  const onType = (next: string) => {
    setLocal(next);
    if (next === '') {
      // Empty input after Change is "unchanged", not a clear. Only Clear sends "".
      onChange(originRef.current);
    } else {
      onChange(next);
    }
  };

  return (
    <Field label={label} htmlFor={editing || !masked ? inputId : undefined} hint={hint} disabled={disabled} readOnly={readOnly}>
      {!editing && masked ? (
        <>
          <span className="msk-mask">{value ? '••••••••••••••••' : <span style={{ letterSpacing: 0, color: 'var(--faint)' }}>Not set</span>}</span>
          <button type="button" className="msk-btn msk-sm" disabled={locked} onClick={beginEdit}>
            {value ? 'Change' : 'Set'}
          </button>
          {showClear ? (
            <button type="button" className="msk-btn msk-sm" disabled={locked} onClick={clear}>Clear</button>
          ) : null}
        </>
      ) : (
        <>
          <input
            id={inputId}
            type="password"
            className="msk-input msk-mono"
            aria-label={name}
            autoFocus={editing}
            placeholder="Paste it here"
            value={showLocal ? local : value}
            disabled={disabled}
            readOnly={readOnly}
            onChange={(e) => onType(e.target.value)}
            style={{ flex: '1 1 240px', width: 'auto' }}
          />
          {showClear ? (
            <button type="button" className="msk-btn msk-sm" disabled={locked} onClick={clear}>Clear</button>
          ) : null}
          {editing ? (
            <button type="button" className="msk-btn msk-sm" disabled={locked} onClick={cancelEdit}>Cancel</button>
          ) : null}
        </>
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
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: number | '';
  onChange: (v: number | '') => void;
  id?: string;
  min?: number;
  max?: number;
  step?: number;
  hint?: ReactNode;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type="number"
        className="msk-input msk-mono"
        aria-label={name}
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
  label?: ReactNode;
  on: boolean;
  onChange: (v: boolean) => void;
  description?: ReactNode;
  inline?: boolean;
  'aria-label'?: string;
} & FieldState) {
  const name = accessibleName(label, ariaLabel) || 'Toggle';
  const sw = (
    <ToggleSwitch
      on={on}
      onChange={onChange}
      disabled={disabled}
      readOnly={readOnly}
      aria-label={name}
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
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  id?: string;
  hint?: ReactNode;
  mono?: boolean;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  // <select> has no readonly; disable interaction when either is set.
  const locked = !!(disabled || readOnly);
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <select
        id={inputId}
        className={mono ? 'msk-select msk-mono' : 'msk-select'}
        aria-label={name}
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

function asTestResult(ret: unknown): TestConnectionResult | null {
  if (!ret || typeof ret !== 'object' || !('ok' in ret)) return null;
  const r = ret as UrlTestResult;
  const text = r.text ?? r.message ?? (r.ok ? 'Connected' : 'Failed');
  return { ok: !!r.ok, text };
}

/** App-supplied connection test. May return a result (the field shows it) or be void when the app drives `testing` / `result`. */
export type UrlTestFn = (
  value: string,
) => void | UrlTestResult | Promise<void | UrlTestResult>;

/** Same shape as `UrlTestFn`; used by `PathField.onTest`. */
export type PathTestFn = UrlTestFn;

function useOwnTest(
  onTest: UrlTestFn | undefined,
  value: string,
  testing: boolean | undefined,
  result: TestConnectionResult | null | undefined,
  relatedKey?: unknown,
) {
  const [ownTesting, setOwnTesting] = useState(false);
  const [ownResult, setOwnResult] = useState<TestConnectionResult | null>(null);
  const isTesting = testing ?? ownTesting;
  const shown = result !== undefined ? result : ownResult;
  useEffect(() => {
    if (result === undefined) setOwnResult(null);
  }, [relatedKey]); // eslint-disable-line react-hooks/exhaustive-deps -- clear only when the related key changes
  const runTest = async () => {
    if (!onTest) return;
    setOwnTesting(true);
    try {
      const ret = await onTest(value);
      const parsed = asTestResult(ret);
      if (parsed) setOwnResult(parsed);
    } catch (e) {
      setOwnResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setOwnTesting(false);
    }
  };
  const clearOwn = () => {
    if (result === undefined) setOwnResult(null);
  };
  return { isTesting, shown, runTest, clearOwn };
}

function TestStatusButton({
  onTest,
  isTesting,
  testLabel,
  disabled,
  shown,
  onClick,
}: {
  onTest?: UrlTestFn;
  isTesting: boolean;
  testLabel: string;
  disabled?: boolean;
  shown: TestConnectionResult | null;
  onClick: () => void;
}) {
  return (
    <>
      {onTest ? (
        <button type="button" className="msk-btn msk-sm" disabled={isTesting || disabled} onClick={onClick}>
          {isTesting ? 'Testing…' : testLabel}
        </button>
      ) : null}
      {shown ? (
        <span className="msk-status" style={{ color: shown.ok ? undefined : 'var(--bad)' }}>
          <span className={shown.ok ? 'msk-dot msk-dot-ok' : 'msk-dot msk-dot-bad'} />
          {shown.text}
        </span>
      ) : null}
    </>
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
  onTest,
  testLabel = 'Test',
  testing,
  result,
  disabled,
  readOnly,
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange?: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  onCopy?: (value: string) => void;
  onTest?: PathTestFn;
  testLabel?: string;
  testing?: boolean;
  result?: TestConnectionResult | null;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  // No onChange remains a display-only path (existing 0.1.1 behaviour).
  const displayOnly = !onChange;
  const isReadOnly = !!readOnly || displayOnly;
  const { isTesting, shown, runTest, clearOwn } = useOwnTest(onTest, value, testing, result);
  return (
    <Field label={label} htmlFor={displayOnly ? undefined : inputId} hint={hint} disabled={disabled} readOnly={isReadOnly}>
      {displayOnly ? (
        <span className="msk-mono" aria-label={name} style={{ overflowWrap: 'anywhere' }}>{value}</span>
      ) : (
        <input
          id={inputId}
          type="text"
          className="msk-input msk-mono"
          aria-label={name}
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          readOnly={readOnly}
          onChange={(e) => { onChange(e.target.value); clearOwn(); }}
        />
      )}
      {onCopy ? (
        <button type="button" className="msk-btn msk-sm" disabled={disabled} onClick={() => onCopy(value)}>Copy path</button>
      ) : null}
      <TestStatusButton
        onTest={onTest}
        isTesting={isTesting}
        testLabel={testLabel}
        disabled={disabled}
        shown={shown}
        onClick={() => void runTest()}
      />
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
  relatedKey,
  disabled,
  readOnly,
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  onTest?: UrlTestFn;
  testLabel?: string;
  testing?: boolean;
  result?: TestConnectionResult | null;
  /** When this value changes, a hook-driven test result is cleared (for example the API key). */
  relatedKey?: unknown;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  const { isTesting, shown, runTest, clearOwn } = useOwnTest(onTest, value, testing, result, relatedKey);

  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly}>
      <input
        id={inputId}
        type="url"
        className="msk-input msk-mono"
        aria-label={name}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        readOnly={readOnly}
        onChange={(e) => { onChange(e.target.value); clearOwn(); }}
        style={{ flex: '1 1 240px', width: 'auto' }}
      />
      <TestStatusButton
        onTest={onTest}
        isTesting={isTesting}
        testLabel={testLabel}
        disabled={disabled}
        shown={shown}
        onClick={() => void runTest()}
      />
    </Field>
  );
}

export function parseJsonText(text: string): { ok: true; value: unknown } | { ok: false; error: string } {
  // Empty / whitespace-only text is valid unset, not an error.
  if (!text.trim()) return { ok: true, value: undefined };
  try {
    return { ok: true, value: JSON.parse(text) as unknown };
  } catch (e) {
    const msg = e instanceof Error ? e.message : 'Invalid JSON';
    return { ok: false, error: msg.replace(/^JSON\.parse:\s*/i, '').replace(/^Unexpected token.*$/i, (s) => s) || 'Invalid JSON' };
  }
}

export function prettyJson(text: string): string | null {
  const r = parseJsonText(text);
  if (!r.ok) return null;
  if (!text.trim()) return '';
  return JSON.stringify(r.value, null, 2);
}

/** A multi-line text row. Pass `json` to validate, show a parse error, and pretty-format. */
export function TextAreaField({
  label,
  value,
  onChange,
  id,
  placeholder,
  hint,
  rows = 6,
  json = false,
  mono,
  disabled,
  readOnly,
  'aria-label': ariaLabel,
}: {
  label: ReactNode;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  placeholder?: string;
  hint?: ReactNode;
  rows?: number;
  json?: boolean;
  mono?: boolean;
  'aria-label'?: string;
} & FieldState) {
  const auto = useId();
  const inputId = id || auto;
  const name = accessibleName(label, ariaLabel);
  const parsed = json ? parseJsonText(value) : null;
  const error = parsed && !parsed.ok ? parsed.error : null;
  return (
    <Field label={label} htmlFor={inputId} hint={hint} disabled={disabled} readOnly={readOnly} top>
      <div className="msk-textarea-wrap">
        <textarea
          id={inputId}
          className={['msk-input', 'msk-textarea', (mono || json) ? 'msk-mono' : ''].filter(Boolean).join(' ')}
          aria-label={name}
          value={value}
          rows={rows}
          placeholder={placeholder}
          disabled={disabled}
          readOnly={readOnly}
          aria-invalid={error ? true : undefined}
          onChange={(e) => onChange(e.target.value)}
        />
        {json ? (
          <div className="msk-textarea-tools">
            <button
              type="button"
              className="msk-btn msk-sm"
              disabled={disabled || readOnly || !parsed || !parsed.ok || !value.trim()}
              onClick={() => {
                const pretty = prettyJson(value);
                if (pretty != null) onChange(pretty);
              }}
            >
              Format
            </button>
            {error ? <span className="msk-field-error">{error}</span> : null}
          </div>
        ) : null}
      </div>
    </Field>
  );
}
