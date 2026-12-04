import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Field, Segmented, SettingsSection } from './Field.js';
import { NumberField, PathField, SecretField, SelectField, TextAreaField, TextField, ToggleField, ToggleSwitch, UrlField, parseJsonText, prettyJson } from './fields.js';
import { isSamePageNavigation, sectionFromSearch, searchWithSection, useDraft, useUnsavedGuard } from './hooks.js';
import { ConfirmDialog, UnsavedChangesDialog } from './dialogs.js';
import { AboutPanel, AuthPanel, MarcarrConnectionPanel, ModuleStatusRow } from './panels.js';
import { SettingsShell } from './SettingsShell.js';
import { SECRET_MASK, normalizeUrl, secretForTest } from './types.js';

afterEach(() => cleanup());

describe('section query helpers', () => {
  it('prefers section over tab and falls back to the first id', () => {
    const ids = ['general', 'plex', 'ai'];
    expect(sectionFromSearch('?section=ai', ids)).toBe('ai');
    expect(sectionFromSearch('?tab=plex', ids)).toBe('plex');
    expect(sectionFromSearch('?section=nope&tab=plex', ids)).toBe('plex');
    expect(sectionFromSearch('', ids)).toBe('general');
    expect(sectionFromSearch('?section=missing', ids, 'ai')).toBe('ai');
  });

  it('writes section and drops tab', () => {
    expect(searchWithSection('?tab=plex&foo=1', 'ai')).toBe('?foo=1&section=ai');
    expect(searchWithSection('', 'general')).toBe('?section=general');
  });
});

describe('useDraft', () => {
  function Probe({ loaded }: { loaded: { general: { theme: string }; plex: { url: string } } | null }) {
    const { draft, set, dirty, changed, discard } = useDraft(loaded);
    if (!draft) return <div>empty</div>;
    return (
      <div>
        <span data-testid="theme">{draft.general.theme}</span>
        <span data-testid="dirty">{String(dirty)}</span>
        <span data-testid="changed">{changed.join(',')}</span>
        <button type="button" onClick={() => set('general', { theme: 'dark' })}>dark</button>
        <button type="button" onClick={discard}>discard</button>
      </div>
    );
  }

  it('merges a section patch, tracks dirty keys, and discards', () => {
    const loaded = { general: { theme: 'system' }, plex: { url: 'http://x' } };
    render(<Probe loaded={loaded} />);
    expect(screen.getByTestId('theme').textContent).toBe('system');
    expect(screen.getByTestId('dirty').textContent).toBe('false');
    fireEvent.click(screen.getByText('dark'));
    expect(screen.getByTestId('theme').textContent).toBe('dark');
    expect(screen.getByTestId('dirty').textContent).toBe('true');
    expect(screen.getByTestId('changed').textContent).toBe('general');
    fireEvent.click(screen.getByText('discard'));
    expect(screen.getByTestId('theme').textContent).toBe('system');
    expect(screen.getByTestId('dirty').textContent).toBe('false');
  });
});

describe('SettingsShell', () => {
  it('renders a sidebar, save bar, and restart badge', () => {
    const onSave = () => {};
    const onDiscard = () => {};
    const onSelect = () => {};
    render(
      <SettingsShell
        sections={[{ id: 'general', label: 'General' }, { id: 'plex', label: 'Plex' }]}
        active="plex"
        onSelect={onSelect}
        dirty
        onSave={onSave}
        onDiscard={onDiscard}
        restartRequired
      >
        <p>Plex body</p>
      </SettingsShell>,
    );
    expect(screen.getByText('Settings').tagName).toBe('H1');
    expect(screen.getByRole('navigation', { name: 'Settings' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Plex' }).getAttribute('aria-current')).toBe('page');
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Discard' })).toBeTruthy();
    expect(screen.getByText('Restart required')).toBeTruthy();
    expect(screen.getByText('Plex body')).toBeTruthy();
  });

  it('disables Save when clean', () => {
    render(
      <SettingsShell
        sections={[{ id: 'general', label: 'General' }]}
        active="general"
        onSelect={() => {}}
        dirty={false}
        onSave={() => {}}
        onDiscard={() => {}}
      >
        ok
      </SettingsShell>,
    );
    expect(screen.getByRole('button', { name: 'Saved' }).hasAttribute('disabled')).toBe(true);
    expect(screen.queryByRole('button', { name: 'Discard' })).toBeNull();
    expect(screen.getByText('All changes saved')).toBeTruthy();
  });
});

describe('fields', () => {
  function SecretProbe() {
    const [v, setV] = useState('••••');
    const [reset, setReset] = useState(0);
    return (
      <>
        <SecretField label="API key" value={v} onChange={setV} reset={reset} />
        <button type="button" onClick={() => { setV('••••'); setReset((n) => n + 1); }}>reload</button>
      </>
    );
  }

  it('keeps a secret masked until Change is pressed, then closes on reset', () => {
    render(<SecretProbe />);
    expect(screen.getByText('••••••••••••••••')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    const box = screen.getByLabelText('API key') as HTMLInputElement;
    expect(box.type).toBe('password');
    fireEvent.change(box, { target: { value: 'sk-new' } });
    expect(box.value).toBe('sk-new');
    fireEvent.click(screen.getByText('reload'));
    expect(screen.getByText('••••••••••••••••')).toBeTruthy();
    expect(screen.queryByLabelText('API key')).toBeNull();
  });

  it('renders a URL test button and the result', () => {
    render(
      <UrlField
        label="Server"
        value="http://127.0.0.1:32400"
        onChange={() => {}}
        onTest={() => {}}
        result={{ ok: true, text: 'Plex is reachable' }}
      />,
    );
    expect(screen.getByRole('button', { name: 'Test' })).toBeTruthy();
    expect(screen.getByText('Plex is reachable')).toBeTruthy();
  });

  it('renders module status pills', () => {
    render(
      <>
        <ModuleStatusRow name="scenes" status="effective" />
        <ModuleStatusRow name="tags" status="blocked" reason="Needs AI" />
        <ModuleStatusRow name="faces" status="degraded" reason="Models missing" />
        <ModuleStatusRow name="ai" status="pending" reason="Waiting for approval in Marcarr" />
      </>,
    );
    expect(screen.getByText('Effective')).toBeTruthy();
    expect(screen.getByText('Blocked')).toBeTruthy();
    expect(screen.getByText('Needs AI')).toBeTruthy();
    expect(screen.getByText('Degraded')).toBeTruthy();
    expect(screen.getByText('Pending')).toBeTruthy();
    expect(screen.getByText('Waiting for approval in Marcarr')).toBeTruthy();
    expect(screen.getByText('Pending').className).toContain('msk-pill-pending');
  });

  it('disables inputs and the URL test button, and marks a field read-only', () => {
    render(
      <>
        <TextField label="Listen address" value="0.0.0.0" onChange={() => {}} disabled />
        <TextField label="Data folder" value="/data" onChange={() => {}} readOnly />
        <UrlField
          label="Server"
          value="http://127.0.0.1:32400"
          onChange={() => {}}
          onTest={() => {}}
          disabled
        />
        <SecretField label="API key" value="••••" onChange={() => {}} disabled />
      </>,
    );
    expect((screen.getByLabelText('Listen address') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText('Data folder') as HTMLInputElement).readOnly).toBe(true);
    expect((screen.getByRole('button', { name: 'Test' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Change' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('renders an inline toggle without a label column, using the label as aria-label', () => {
    render(
      <span>
        <ToggleField inline label="Search closely" on={false} onChange={() => {}} />
        <ToggleSwitch on aria-label="Use action tags" onChange={() => {}} />
      </span>,
    );
    const close = screen.getByRole('switch', { name: 'Search closely' });
    expect(close).toBeTruthy();
    expect(close.closest('.msk-field')).toBeNull();
    expect(close.closest('.msk-toggle-inline')).toBeTruthy();
    expect(screen.queryByText('Search closely')).toBeNull();
    expect(screen.getByRole('switch', { name: 'Use action tags' }).getAttribute('aria-checked')).toBe('true');
  });
});

describe('Field and Segmented', () => {
  it('associates a label with a control and switches a segmented value', () => {
    function SegProbe() {
      const [v, setV] = useState<'dark' | 'light'>('dark');
      return (
        <Field label="Theme" htmlFor="theme">
          <span id="theme">{v}</span>
          <Segmented label="Theme" value={v} options={[['dark', 'Dark'], ['light', 'Light']]} onChange={setV} />
        </Field>
      );
    }
    render(<SegProbe />);
    expect(screen.getByText('Theme').getAttribute('for')).toBe('theme');
    fireEvent.click(screen.getByRole('button', { name: 'Light' }));
    expect(screen.getByText('light')).toBeTruthy();
  });
});

describe('MarcarrConnectionPanel', () => {
  it('renders children and the extra slot inside the Marcarr section', () => {
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        onChange={() => {}}
        extra={<span>Register toggle</span>}
      >
        <span>App address and timeout</span>
      </MarcarrConnectionPanel>,
    );
    const section = screen.getByRole('region', { name: 'Marcarr' });
    expect(section.textContent).toContain('Register toggle');
    expect(section.textContent).toContain('App address and timeout');
    expect(screen.getByLabelText('URL')).toBeTruthy();
  });

  it('disables or locks individual fields', () => {
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        registerKey="••••"
        onChange={() => {}}
        onTest={() => {}}
        urlDisabled
        apiKeyDisabled
        registerKeyReadOnly
      />,
    );
    expect((screen.getByLabelText('URL') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Test' }) as HTMLButtonElement).disabled).toBe(true);
    const changeButtons = screen.getAllByRole('button', { name: 'Change' }) as HTMLButtonElement[];
    expect(changeButtons).toHaveLength(2);
    expect(changeButtons.every((b) => b.disabled)).toBe(true);
  });

  it('applies a panel-level disabled flag to every built-in field', () => {
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        registerKey=""
        onChange={() => {}}
        onTest={() => {}}
        disabled
      />,
    );
    expect((screen.getByLabelText('URL') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Test' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Set' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Change' }) as HTMLButtonElement).disabled).toBe(true);
  });
});


describe('useDraft identity', () => {
  function Probe({
    loaded,
    version,
  }: {
    loaded: { general: { theme: string }; plex: { url: string } } | null;
    version?: unknown;
  }) {
    const opts = version !== undefined ? { version } : undefined;
    const { draft, set, dirty } = useDraft(loaded, opts);
    if (!draft) return <div>empty</div>;
    return (
      <div>
        <span data-testid="theme">{draft.general.theme}</span>
        <span data-testid="dirty">{String(dirty)}</span>
        <button type="button" onClick={() => set('general', { theme: 'dark' })}>dark</button>
      </div>
    );
  }

  it('does not reset when loaded is a new object with the same values', () => {
    const first = { general: { theme: 'system' }, plex: { url: 'http://x' } };
    const { rerender } = render(<Probe loaded={first} />);
    fireEvent.click(screen.getByText('dark'));
    expect(screen.getByTestId('theme').textContent).toBe('dark');
    expect(screen.getByTestId('dirty').textContent).toBe('true');
    rerender(<Probe loaded={{ general: { theme: 'system' }, plex: { url: 'http://x' } }} />);
    expect(screen.getByTestId('theme').textContent).toBe('dark');
    expect(screen.getByTestId('dirty').textContent).toBe('true');
  });

  it('resets when loaded values actually change', () => {
    const { rerender } = render(<Probe loaded={{ general: { theme: 'system' }, plex: { url: 'http://x' } }} />);
    fireEvent.click(screen.getByText('dark'));
    rerender(<Probe loaded={{ general: { theme: 'light' }, plex: { url: 'http://x' } }} />);
    expect(screen.getByTestId('theme').textContent).toBe('light');
    expect(screen.getByTestId('dirty').textContent).toBe('false');
  });

  it('replaces the draft only when the version key changes', () => {
    const v1 = { general: { theme: 'system' }, plex: { url: 'http://x' } };
    const { rerender } = render(<Probe loaded={v1} version={1} />);
    fireEvent.click(screen.getByText('dark'));
    rerender(<Probe loaded={{ general: { theme: 'light' }, plex: { url: 'http://y' } }} version={1} />);
    expect(screen.getByTestId('theme').textContent).toBe('dark');
    rerender(<Probe loaded={{ general: { theme: 'light' }, plex: { url: 'http://y' } }} version={2} />);
    expect(screen.getByTestId('theme').textContent).toBe('light');
    expect(screen.getByTestId('dirty').textContent).toBe('false');
  });
});

describe('useUnsavedGuard', () => {
  it('adds a beforeunload listener while when is true, and calls onBlock when the blocker trips', () => {
    const add = vi.spyOn(window, 'addEventListener');
    const remove = vi.spyOn(window, 'removeEventListener');
    const onBlock = vi.fn();
    function Guard({ when, state }: { when: boolean; state: 'unblocked' | 'blocked' }) {
      const blocker = {
        state,
        proceed: () => {},
        reset: () => {},
      };
      useUnsavedGuard({ when, blocker, onBlock });
      return <div>g</div>;
    }
    const { rerender, unmount } = render(<Guard when={false} state="unblocked" />);
    const before = add.mock.calls.filter((c) => c[0] === 'beforeunload').length;
    rerender(<Guard when state="unblocked" />);
    expect(add.mock.calls.filter((c) => c[0] === 'beforeunload').length).toBeGreaterThan(before);
    rerender(<Guard when state="blocked" />);
    expect(onBlock).toHaveBeenCalledTimes(1);
    expect(onBlock.mock.calls[0][0]).toEqual(expect.objectContaining({ proceed: expect.any(Function), reset: expect.any(Function) }));
    unmount();
    expect(remove.mock.calls.some((c) => c[0] === 'beforeunload')).toBe(true);
    add.mockRestore();
    remove.mockRestore();
  });

  it('wrapNavigate blocks programmatic leave, allows ?section= changes, and proceed() continues', () => {
    const navigate = vi.fn();
    const onBlock = vi.fn();
    function Probe({ when }: { when: boolean }) {
      const { wrapNavigate } = useUnsavedGuard({ when, onBlock });
      const go = wrapNavigate(navigate);
      return (
        <div>
          <button type="button" onClick={() => go('/library')}>leave</button>
          <button type="button" onClick={() => go({ search: '?section=plex' })}>section</button>
          <button type="button" onClick={() => go('?section=ai')}>query</button>
          <button type="button" onClick={() => go(-1)}>back</button>
        </div>
      );
    }
    const { rerender } = render(<Probe when={false} />);
    fireEvent.click(screen.getByText('leave'));
    expect(navigate).toHaveBeenCalledWith('/library', undefined);
    navigate.mockClear();

    rerender(<Probe when />);
    fireEvent.click(screen.getByText('section'));
    fireEvent.click(screen.getByText('query'));
    expect(navigate).toHaveBeenCalledWith({ search: '?section=plex' }, undefined);
    expect(navigate).toHaveBeenCalledWith('?section=ai', undefined);
    expect(onBlock).not.toHaveBeenCalled();
    navigate.mockClear();

    fireEvent.click(screen.getByText('leave'));
    expect(navigate).not.toHaveBeenCalled();
    expect(onBlock).toHaveBeenCalledTimes(1);
    const tx = onBlock.mock.calls[0][0] as { proceed: () => void; reset: () => void };
    tx.reset();
    expect(navigate).not.toHaveBeenCalled();
    tx.proceed();
    expect(navigate).toHaveBeenCalledWith('/library', undefined);

    onBlock.mockClear();
    navigate.mockClear();
    fireEvent.click(screen.getByText('back'));
    expect(navigate).not.toHaveBeenCalled();
    expect(onBlock).toHaveBeenCalledTimes(1);
    onBlock.mock.calls[0][0].proceed();
    expect(navigate).toHaveBeenCalledWith(-1);
  });

  it('treats search-only targets as the same page and history deltas as a leave', () => {
    expect(isSamePageNavigation('?section=general')).toBe(true);
    expect(isSamePageNavigation({ search: '?section=plex' })).toBe(true);
    expect(isSamePageNavigation('/library')).toBe(false);
    expect(isSamePageNavigation(-1)).toBe(false);
  });
});

describe('SecretField clear and dirty', () => {
  function SecretProbe({ initial = SECRET_MASK }: { initial?: string }) {
    const [v, setV] = useState(initial);
    const [changes, setChanges] = useState<string[]>([]);
    return (
      <>
        <SecretField label="API key" value={v} onChange={(next) => { setChanges((xs) => [...xs, next]); setV(next); }} />
        <span data-testid="value">{v}</span>
        <span data-testid="changes">{JSON.stringify(changes)}</span>
        <span data-testid="dirty">{String(v !== initial)}</span>
      </>
    );
  }

  it('does not mark dirty when Change is clicked, only when a value is typed', () => {
    render(<SecretProbe />);
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    expect(screen.getByTestId('value').textContent).toBe(SECRET_MASK);
    expect(screen.getByTestId('dirty').textContent).toBe('false');
    expect(screen.getByTestId('changes').textContent).toBe('[]');
    const box = screen.getByLabelText('API key') as HTMLInputElement;
    expect(box.value).toBe('');
    fireEvent.change(box, { target: { value: 'sk-new' } });
    expect(screen.getByTestId('value').textContent).toBe('sk-new');
    expect(screen.getByTestId('dirty').textContent).toBe('true');
  });

  it('Clear sets an empty value (explicit clear, not the mask)', () => {
    render(<SecretProbe />);
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    expect(screen.getByTestId('value').textContent).toBe('');
    expect(screen.getByTestId('changes').textContent).toBe('[""]');
    expect(screen.getByText('Not set')).toBeTruthy();
  });

  it('Clear after Change sends empty rather than restoring the mask', () => {
    render(<SecretProbe />);
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    expect(screen.getByTestId('value').textContent).toBe('');
    expect(screen.getByText('Not set')).toBeTruthy();
  });
});

describe('UrlField onTest hook', () => {
  it('runs an app-supplied async test and shows ok/message without a result prop', async () => {
    const onTest = vi.fn(async (url: string) => ({ ok: true, message: `Reached ${url}` }));
    render(<UrlField label="Server" value="http://arr.local:8989" onChange={() => {}} onTest={onTest} />);
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    expect(await screen.findByText('Reached http://arr.local:8989')).toBeTruthy();
    expect(onTest).toHaveBeenCalledWith('http://arr.local:8989');
  });
});

describe('PathField onTest hook', () => {
  it('runs an app-supplied async test and shows ok/message like UrlField', async () => {
    const onTest = vi.fn(async (path: string) => ({ ok: true, message: `Found ${path}` }));
    render(<PathField label="Series folder" value="/media/tv" onChange={() => {}} onTest={onTest} />);
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    expect(await screen.findByText('Found /media/tv')).toBeTruthy();
    expect(onTest).toHaveBeenCalledWith('/media/tv');
  });

  it('disables the Test button when the field is disabled', () => {
    render(<PathField label="Series folder" value="/media/tv" onChange={() => {}} onTest={() => {}} disabled />);
    expect((screen.getByRole('button', { name: 'Test' }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('TextAreaField', () => {
  it('edits multiline text', () => {
    function Probe() {
      const [v, setV] = useState('one');
      return <TextAreaField label="Notes" value={v} onChange={setV} />;
    }
    render(<Probe />);
    const box = screen.getByLabelText('Notes') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'one\ntwo' } });
    expect(box.value).toBe('one\ntwo');
  });

  it('validates JSON, shows an error, and pretty-formats', () => {
    function Probe() {
      const [v, setV] = useState('{"a":1}');
      return <TextAreaField label="Scene rules" value={v} onChange={setV} json />;
    }
    const { rerender } = render(<Probe />);
    expect(screen.getByRole('button', { name: 'Format' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Format' }));
    expect(prettyJson('{"a":1}')).toBe(JSON.stringify({ a: 1 }, null, 2));
    expect((screen.getByLabelText('Scene rules') as HTMLTextAreaElement).value).toBe(JSON.stringify({ a: 1 }, null, 2));

    function Bad() {
      const [v, setV] = useState('{not json');
      return <TextAreaField label="Scene rules" value={v} onChange={setV} json />;
    }
    rerender(<Bad />);
    expect((screen.getByRole('button', { name: 'Format' }) as HTMLButtonElement).disabled).toBe(true);
    expect(document.querySelector('.msk-field-error')?.textContent).toMatch(/JSON|Unexpected|position|token/i);
  });
});

describe('SettingsShell error slot', () => {
  it('renders a load or save error in the alert slot', () => {
    render(
      <SettingsShell
        sections={[{ id: 'general', label: 'General' }]}
        active="general"
        onSelect={() => {}}
        dirty
        onSave={() => {}}
        onDiscard={() => {}}
        error="Could not save: connection refused"
      >
        body
      </SettingsShell>,
    );
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('Could not save: connection refused');
  });
});

describe('AuthPanel slots and ReactNode labels', () => {
  it('renders children, extra, and hint slots inside Access', () => {
    render(
      <AuthPanel description="Who can use the API." hint="Keys are shown once." adminHint="Keep this safe." extra={<span>Extra row</span>}>
        <span>Child row</span>
      </AuthPanel>,
    );
    const section = screen.getByRole('region', { name: 'Access' });
    expect(section.textContent).toContain('Who can use the API.');
    expect(section.textContent).toContain('Keys are shown once.');
    expect(section.textContent).toContain('Keep this safe.');
    expect(section.textContent).toContain('Extra row');
    expect(section.textContent).toContain('Child row');
  });

  it('accepts a ReactNode label on SecretField and ToggleField', () => {
    render(
      <>
        <SecretField label={<span>Plex <em>token</em></span>} aria-label="Plex token" value="" onChange={() => {}} />
        <ToggleField label={<span>Write labels</span>} aria-label="Write labels" on={false} onChange={() => {}} />
      </>,
    );
    expect(screen.getByText('token').tagName).toBe('EM');
    expect(screen.getByRole('switch', { name: 'Write labels' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Set' })).toBeTruthy();
  });
});

describe('stacked SettingsSections', () => {
  it('renders consecutive sections that the stylesheet spaces apart', () => {
    render(
      <>
        <SettingsSection id="backup" title="Backup"><p>export</p></SettingsSection>
        <SettingsSection id="about" title="About"><p>version</p></SettingsSection>
      </>,
    );
    const backup = screen.getByRole('region', { name: 'Backup' });
    const about = screen.getByRole('region', { name: 'About' });
    expect(backup.nextElementSibling).toBe(about);
    expect(backup.className).toContain('msk-section');
  });
});

describe('kit 0.1.4 Doblarr findings', () => {
  it('lets MarcarrConnectionPanel take custom hints and render an onTest result', async () => {
    const onTest = vi.fn(async () => ({ ok: true, message: 'Reachable' }));
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        onChange={() => {}}
        urlHint="Custom URL hint"
        onTest={onTest}
      />,
    );
    expect(screen.getByText('Custom URL hint')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    expect(await screen.findByText('Reachable')).toBeTruthy();
    expect(onTest).toHaveBeenCalled();
  });

  it('renders UnsavedChangesDialog Leave / Cancel and calls proceed or reset', () => {
    const proceed = vi.fn();
    const reset = vi.fn();
    const onResolved = vi.fn();
    const { rerender } = render(
      <UnsavedChangesDialog transaction={{ proceed, reset }} onResolved={onResolved} />,
    );
    expect(screen.getByRole('dialog', { name: 'Leave settings?' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(reset).toHaveBeenCalled();
    expect(proceed).not.toHaveBeenCalled();
    expect(onResolved).toHaveBeenCalled();

    proceed.mockClear();
    reset.mockClear();
    onResolved.mockClear();
    rerender(<UnsavedChangesDialog transaction={{ proceed, reset }} onResolved={onResolved} />);
    fireEvent.click(screen.getByRole('button', { name: 'Leave' }));
    expect(proceed).toHaveBeenCalled();
    expect(reset).not.toHaveBeenCalled();
  });

  it('restores the masked secret when Cancel is clicked in edit mode', () => {
    function Probe() {
      const [v, setV] = useState(SECRET_MASK);
      return (
        <>
          <SecretField label="API key" value={v} onChange={setV} />
          <span data-testid="draft">{v}</span>
        </>
      );
    }
    render(<Probe />);
    fireEvent.click(screen.getByRole('button', { name: 'Change' }));
    const box = screen.getByLabelText('API key') as HTMLInputElement;
    fireEvent.change(box, { target: { value: 'new-secret' } });
    expect(screen.getByTestId('draft').textContent).toBe('new-secret');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByTestId('draft').textContent).toBe(SECRET_MASK);
    expect(screen.getByRole('button', { name: 'Change' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
  });

  it('clears a UrlField test result when relatedKey changes', async () => {
    function Probe() {
      const [key, setKey] = useState('k1');
      return (
        <>
          <UrlField
            label="URL"
            value="http://example.test"
            onChange={() => {}}
            relatedKey={key}
            onTest={async () => ({ ok: true, text: 'Connected' })}
          />
          <button type="button" onClick={() => setKey('k2')}>change key</button>
        </>
      );
    }
    render(<Probe />);
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    expect(await screen.findByText('Connected')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'change key' }));
    expect(screen.queryByText('Connected')).toBeNull();
  });

  it('accepts aria-label on every field type', () => {
    render(
      <>
        <TextField label={<span>Host <em>name</em></span>} aria-label="Host name" value="" onChange={() => {}} />
        <NumberField label={<span>Port</span>} aria-label="Port" value={80} onChange={() => {}} />
        <SelectField label={<span>Region</span>} aria-label="Region" value="a" onChange={() => {}} options={[{ value: 'a', label: 'A' }]} />
        <PathField label={<span>Folder</span>} aria-label="Folder" value="/data" onChange={() => {}} />
        <UrlField label={<span>Endpoint</span>} aria-label="Endpoint" value="http://x" onChange={() => {}} />
        <TextAreaField label={<span>Rules</span>} aria-label="Rules" value="" onChange={() => {}} />
      </>,
    );
    expect(screen.getByRole('textbox', { name: 'Host name' })).toBeTruthy();
    expect(screen.getByRole('spinbutton', { name: 'Port' })).toBeTruthy();
    expect(screen.getByRole('combobox', { name: 'Region' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Folder' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Endpoint' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Rules' })).toBeTruthy();
  });

  it('treats empty JSON text as valid unset, not an error', () => {
    expect(parseJsonText('')).toEqual({ ok: true, value: undefined });
    expect(parseJsonText('   ')).toEqual({ ok: true, value: undefined });
    render(<TextAreaField label="Scene rules" value="" onChange={() => {}} json />);
    expect(document.querySelector('.msk-field-error')).toBeNull();
    expect((screen.getByRole('button', { name: 'Format' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('uses ConfirmDialog in AuthPanel instead of window.confirm', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    const onRenew = vi.fn(async () => 'mk-new');
    const onRevoke = vi.fn(async () => {});
    render(
      <AuthPanel
        adminSet
        onRenewAdminKey={onRenew}
        onRevokeKey={onRevoke}
        keys={[{ id: 'k1', name: 'App key' }]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'New admin key' }));
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: 'Make a new admin key?' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onRenew).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'New admin key' }));
    fireEvent.click(screen.getByRole('button', { name: 'Make new key' }));
    expect(await screen.findByText('mk-new')).toBeTruthy();
    expect(onRenew).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    expect(confirmSpy).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    expect(dialog).toBeTruthy();
    const confirmBtn = dialog.querySelector('.msk-dialog-actions .msk-danger') as HTMLButtonElement;
    expect(confirmBtn).toBeTruthy();
    fireEvent.click(confirmBtn);
    expect(onRevoke).toHaveBeenCalledWith('k1');
    confirmSpy.mockRestore();
  });

  it('renders AboutPanel with the fixed row order', () => {
    render(
      <AboutPanel
        version="0.3.3"
        updatesHref="https://example.test/releases"
        dataFolder="/var/marcarr"
        logs={<a href="/logs">Open logs</a>}
        links={[{ label: 'Star on GitHub', href: 'https://github.com/jhd3197/marcarr' }]}
        support="If this is useful, star the project."
      />,
    );
    const about = screen.getByRole('region', { name: 'About' });
    const labels = [...about.querySelectorAll('.msk-label')].map((el) => el.textContent);
    expect(labels).toEqual(['Version', 'Updates', 'Data folder', 'Logs', 'Links']);
    expect(screen.getByText('0.3.3')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Check' }).getAttribute('href')).toBe('https://example.test/releases');
    expect(screen.getByText('/var/marcarr')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open logs' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Star on GitHub' })).toBeTruthy();
  });

  it('inserts an optional Uptime row after Version and omits it when unset', () => {
    const { rerender } = render(
      <AboutPanel
        version="0.3.4"
        uptime="3h 12m"
        uptimeHint="Since the process started."
        updatesHref="https://example.test/releases"
        dataFolder="/var/marcarr"
      />,
    );
    const about = screen.getByRole('region', { name: 'About' });
    expect([...about.querySelectorAll('.msk-label')].map((el) => el.textContent)).toEqual(
      ['Version', 'Uptime', 'Updates', 'Data folder'],
    );
    expect(screen.getByText('3h 12m')).toBeTruthy();
    expect(screen.getByText('Since the process started.')).toBeTruthy();

    rerender(
      <AboutPanel
        version="0.3.4"
        updatesHref="https://example.test/releases"
        dataFolder="/var/marcarr"
      />,
    );
    expect([...about.querySelectorAll('.msk-label')].map((el) => el.textContent)).toEqual(
      ['Version', 'Updates', 'Data folder'],
    );
    expect(screen.queryByText('3h 12m')).toBeNull();
  });

  it('only falls back to the stored key when the URL equals the saved URL', () => {
    expect(secretForTest('••••', { savedSecret: 'stored', draftUrl: 'http://a', savedUrl: 'http://a' })).toBe('stored');
    expect(secretForTest('••••', { savedSecret: 'stored', draftUrl: 'http://b', savedUrl: 'http://a' })).toBe('');
    expect(secretForTest('', { savedSecret: 'stored', draftUrl: 'http://a', savedUrl: 'http://a' })).toBe('');
    expect(secretForTest('new-key', { savedSecret: 'stored', draftUrl: 'http://b', savedUrl: 'http://a' })).toBe('new-key');
  });

  it('treats URLs as equal after normalizing trailing slashes and scheme/host case', () => {
    expect(normalizeUrl('HTTP://Host.Example/path/')).toBe('http://host.example/path');
    expect(secretForTest('••••', {
      savedSecret: 'stored',
      draftUrl: 'HTTP://Host.Example/path/',
      savedUrl: 'http://host.example/path',
    })).toBe('stored');
    expect(secretForTest('••••', {
      savedSecret: 'stored',
      draftUrl: 'http://host.example/path',
      savedUrl: 'http://host.example/other/',
    })).toBe('');
  });

  it('trims trailing slashes on invalid URLs without a regex, including a long run', () => {
    expect(normalizeUrl('not a url/')).toBe('not a url');
    expect(normalizeUrl('not a url///')).toBe('not a url');
    expect(normalizeUrl('/')).toBe('/');
    expect(normalizeUrl('////')).toBe('////');
    const many = '/'.repeat(10000);
    expect(normalizeUrl(many)).toBe(many);
    expect(normalizeUrl(`bad-url${'/'.repeat(5000)}`)).toBe('bad-url');
    expect(normalizeUrl('HTTP://Host.Example/path/')).toBe('http://host.example/path');
  });

  it('treats any run of bullets as a mask, including a long run', () => {
    const many = '•'.repeat(10000);
    expect(secretForTest(many, { savedSecret: 'stored', draftUrl: 'http://a', savedUrl: 'http://a' })).toBe('stored');
    expect(secretForTest(many, { savedSecret: 'stored', draftUrl: 'http://b', savedUrl: 'http://a' })).toBe('');
    expect(secretForTest(`${many}x`, { savedSecret: 'stored', draftUrl: 'http://a', savedUrl: 'http://a' })).toBe(`${many}x`);
  });

  it('honours ConfirmDialog danger with the danger style, not the accent', () => {
    render(
      <ConfirmDialog
        open
        title="Remove this key?"
        danger
        confirmLabel="Remove"
        onConfirm={() => {}}
        onCancel={() => {}}
      />,
    );
    const btn = screen.getByRole('button', { name: 'Remove' });
    expect(btn.className).toContain('msk-danger');
    expect(btn.className).not.toContain('msk-pri');
  });

  it('keeps the UnsavedChangesDialog Leave button on the accent style', () => {
    render(<UnsavedChangesDialog transaction={{ proceed: () => {}, reset: () => {} }} />);
    const leave = screen.getByRole('button', { name: 'Leave' });
    expect(leave.className).toContain('msk-pri');
    expect(leave.className).not.toContain('msk-danger');
  });

  it('accepts custom MarcarrConnectionPanel row labels', () => {
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        registerKey="••••"
        urlLabel="Marcarr URL"
        apiKeyLabel="Marcarr API key"
        registerKeyLabel="Register-only key"
        onChange={() => {}}
      />,
    );
    expect(screen.getByLabelText('Marcarr URL')).toBeTruthy();
    expect(screen.getByText('Marcarr API key')).toBeTruthy();
    expect(screen.getByText('Register-only key')).toBeTruthy();
  });

  it('lets MarcarrConnectionPanel drive Testing… when testing is omitted', async () => {
    let finish: (v: { ok: boolean; text: string }) => void = () => {};
    const onTest = vi.fn(() => new Promise<{ ok: boolean; text: string }>((resolve) => { finish = resolve; }));
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="••••"
        onChange={() => {}}
        onTest={onTest}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Test' }));
    expect(await screen.findByRole('button', { name: 'Testing…' })).toBeTruthy();
    finish({ ok: true, text: 'Connected' });
    expect(await screen.findByText('Connected')).toBeTruthy();
  });

  it('shows an Updates hint and fires a Star link onClick', () => {
    const onStar = vi.fn();
    render(
      <AboutPanel
        version="0.3.5"
        updatesHref="https://example.test/releases"
        updatesHint="Asks GitHub only when you press Check."
        dataFolder="/var/marcarr"
        links={[{ label: 'Star on GitHub', href: 'https://github.com/jhd3197/marcarr', onClick: onStar }]}
      />,
    );
    expect(screen.getByText('Asks GitHub only when you press Check.')).toBeTruthy();
    fireEvent.click(screen.getByRole('link', { name: 'Star on GitHub' }));
    expect(onStar).toHaveBeenCalledTimes(1);
  });
});

describe('kit 0.1.6 Doblarr findings', () => {
  it('gives MarcarrConnectionPanel inputs the human label, not a shown config key', () => {
    render(
      <MarcarrConnectionPanel
        url="http://127.0.0.1:7470"
        apiKey="secret-value"
        registerKey="register-value"
        urlLabel={<>URL<code className="settings-key">marcarr.url</code></>}
        apiKeyLabel={<>API key<code className="settings-key">marcarr.api_key</code></>}
        registerKeyLabel={<>Register key<code className="settings-key">marcarr.register_key</code></>}
        onChange={() => {}}
      />,
    );
    const url = screen.getByRole('textbox', { name: 'URL' }) as HTMLInputElement;
    expect(url.getAttribute('aria-label')).toBe('URL');
    expect(url.labels?.[0]?.textContent).toContain('marcarr.url');
    expect(screen.queryByRole('textbox', { name: 'marcarr.url' })).toBeNull();

    const apiKey = screen.getByLabelText('API key') as HTMLInputElement;
    expect(apiKey.getAttribute('aria-label')).toBe('API key');
    expect(apiKey.getAttribute('id')).toBe('msk-marcarr-key');
    expect(screen.queryByLabelText('marcarr.api_key')).toBeNull();

    const registerKey = screen.getByLabelText('Register key') as HTMLInputElement;
    expect(registerKey.getAttribute('aria-label')).toBe('Register key');
    expect(screen.queryByLabelText('marcarr.register_key')).toBeNull();
  });

  it('passes extra AboutLink attributes through to the anchor', () => {
    render(
      <AboutPanel
        version="0.3.7.dev0"
        updatesHref="https://example.test/releases"
        dataFolder="/var/marcarr"
        links={[{
          label: 'Release notes',
          href: 'https://example.test/notes.pdf',
          download: 'notes.pdf',
          className: 'about-notes',
          'aria-label': 'Download the release notes',
          'data-track': 'about-notes',
        }]}
      />,
    );
    const link = screen.getByRole('link', { name: 'Download the release notes' });
    expect(link.getAttribute('href')).toBe('https://example.test/notes.pdf');
    expect(link.getAttribute('download')).toBe('notes.pdf');
    expect(link.getAttribute('data-track')).toBe('about-notes');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noreferrer');
    expect(link.className.split(/\s+/)).toEqual(expect.arrayContaining(['msk-btn', 'msk-sm', 'about-notes']));
    expect(link.textContent).toBe('Release notes');
  });

  it('documents kit danger and warning tokens and keeps yellow theme rules opt-in', () => {
    const dir = dirname(fileURLToPath(import.meta.url));
    const settings = readFileSync(join(dir, 'settings.css'), 'utf8');
    const tokens = readFileSync(join(dir, 'tokens.css'), 'utf8');

    expect(settings).toContain('--kit-danger-contrast: #fff;');
    expect(settings).toContain('--kit-warning: var(--warn, var(--warning, var(--color-warning, #f0a04b)));');
    expect(settings).toContain('--kit-warning-contrast: var(--warn-contrast, var(--warning-contrast, var(--color-on-warning, #fff)));');
    expect(settings).toContain('background:var(--kit-warning)');
    expect(settings).toContain('color:var(--kit-warning-contrast)');
    expect(settings).not.toContain('background:var(--warn)');

    const selectors = tokens.split('\n').map((line) => line.trim()).filter((line) => line.endsWith('{'));
    expect(selectors.some((line) => line.includes('.t-dark') || line.includes('.t-light'))).toBe(false);
    expect(selectors.some((line) => line.includes('.msk-theme-dark'))).toBe(true);
    expect(selectors.some((line) => line.includes('.msk-theme-light'))).toBe(true);
    expect(tokens).toContain('.msk-theme-dark');
    expect(tokens).toContain('.msk-theme-light');
  });
});
