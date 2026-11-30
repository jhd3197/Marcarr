import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Field, Segmented, SettingsSection } from './Field.js';
import { PathField, SecretField, TextAreaField, TextField, ToggleField, ToggleSwitch, UrlField, prettyJson } from './fields.js';
import { isSamePageNavigation, sectionFromSearch, searchWithSection, useDraft, useUnsavedGuard } from './hooks.js';
import { AuthPanel, MarcarrConnectionPanel, ModuleStatusRow } from './panels.js';
import { SettingsShell } from './SettingsShell.js';
import { SECRET_MASK } from './types.js';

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
