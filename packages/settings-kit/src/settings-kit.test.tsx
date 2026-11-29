import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { Field, Segmented } from './Field.js';
import { SecretField, UrlField } from './fields.js';
import { sectionFromSearch, searchWithSection, useDraft } from './hooks.js';
import { ModuleStatusRow } from './panels.js';
import { SettingsShell } from './SettingsShell.js';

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
      </>,
    );
    expect(screen.getByText('Effective')).toBeTruthy();
    expect(screen.getByText('Blocked')).toBeTruthy();
    expect(screen.getByText('Needs AI')).toBeTruthy();
    expect(screen.getByText('Degraded')).toBeTruthy();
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
