# @marcarr/settings-kit

Shared settings page chrome, fields, and theme tokens for [Marcarr](https://github.com/jhd3197/marcarr), FansCut, and Doblarr. The three settings pages should look the same; Marcarr's is the reference.

See [docs/SETTINGS-SPEC.md](../../docs/SETTINGS-SPEC.md) for the section order and naming the apps must follow.

## Install

This package is not on the public npm registry. Install a tagged tarball (no extra credentials):

```sh
npm install https://github.com/jhd3197/marcarr/releases/download/settings-kit-v0.1.4/marcarr-settings-kit-0.1.4.tgz
```

Pin the tag you want. In the Marcarr repo itself, the UI depends on the local folder:

```json
"@marcarr/settings-kit": "file:../packages/settings-kit"
```

## Use

```tsx
import { SettingsShell, SettingsSection, UrlField, SecretField, useDraft, useUnsavedGuard, sectionFromSearch, searchWithSection } from '@marcarr/settings-kit';
import '@marcarr/settings-kit/tokens.css';
import '@marcarr/settings-kit/settings.css';

const SECTIONS = [
  { id: 'general', label: 'General' },
  { id: 'marcarr', label: 'Marcarr' },
];
```

Wrap the page in `SettingsShell` (sidebar, header, sticky save bar, optional restart badge, optional `error` slot). Put each section's fields in `SettingsSection`. Import `tokens.css` if the host app does not already define the same CSS variables (Marcarr does, in `ui/src/styles/base.css`).

### Theming

Toggles, primary buttons (**Save changes**, **Leave**), focus rings, and
unsaved-changes text use `--kit-accent`, `--kit-accent-hover`, and
`--kit-accent-contrast`. The fallback chain is the host's `--accent` /
`--accent-h` / `--ink`, then `--color-accent` / `--color-accent-700` /
`--color-on-accent`, then Marcarr yellow (`#f5d547`) and ink (`#171b20`).
`--kit-accent-soft` is a tint for host chrome such as a star-the-repo
card.

Destructive confirms use `--kit-danger` (from `--bad`, then `--danger`,
then `#f0706a`) and `--kit-danger-contrast` (default `#fff`). The Restart
required badge, degraded status pills, and warning dots use
`--kit-warning` (from `--warn`, then `--warning`, then
`--color-warning`, then `#f0a04b`) and `--kit-warning-contrast` (from
`--warn-contrast`, then `--warning-contrast`, then `--color-on-warning`,
then `#fff`).

Set the `--kit-*` variables to override the chain; Marcarr needs no
change because it already sets `--accent` and `--warn`:

```css
.msk-page, .msk-dialog-backdrop {
  --kit-accent: var(--color-accent);
  --kit-accent-hover: var(--color-accent-700);
  --kit-accent-contrast: var(--color-on-accent);
  --kit-danger: var(--danger);
  --kit-danger-contrast: var(--color-on-accent);
  --kit-warning: var(--color-warning);
  --kit-warning-contrast: var(--color-on-warning);
}
```

`tokens.css` does not set any theme variables on `.t-dark` / `.t-light`.
Add `.msk-theme-dark` or `.msk-theme-light` only when you want the
kit's yellow palette from that file. Hosts that reuse `.t-dark` /
`.t-light` for their own tokens keep those colours.

Peer dependencies: `react` and `react-dom` >= 18. There is no hard dependency on react-router.

### Secrets

`SecretField` shows `••••` until Change / Set. Clicking Change does not mark the draft dirty. **Clear** sets the value to `""`.

When you save, send the field as:

| Draft value | Meaning | Marcarr `ConfigBase.merge_update` |
| --- | --- | --- |
| `••••` (`SECRET_MASK`) | Unchanged | Keeps the stored secret |
| `""` | Cleared (only after Clear) | Writes an empty `Secret()` field; in a SECRET_MAPS dict such as `ai.keys`, removes that entry |
| any other string | New secret | Stores it |

Do not treat an emptied Change box as a clear.

Once Change or Set has opened the editor, **Cancel** restores the previous
(masked) value and closes it.

When testing a connection, use `secretForTest(draftSecret, { savedSecret,
draftUrl, savedUrl })` so a masked key falls back to the stored secret
only if the URL equals the saved URL. If the URL changed, the stored key
is not sent to the new host.

`AboutPanel` is the only About layout: Version, optional Uptime, Updates
(with Check), Data folder, Logs, and Links / Support. Marcarr’s settings
page uses it. Pass `uptime` (and optional `uptimeHint`) to show the
Uptime row; omit it when the app has no such value.

`AuthPanel` confirms “New admin key” and “Revoke” with `ConfirmDialog`,
not `window.confirm()`.

### Unsaved-changes guard (react-router adapter)

`useDraft` already warns before unload. For in-app navigation, use `useUnsavedGuard` with your router's blocker. react-router v6.4+, v7 and v8:

```tsx
import { useState } from 'react';
import { useBlocker } from 'react-router'; // or 'react-router-dom'
import { UnsavedChangesDialog, useUnsavedGuard } from '@marcarr/settings-kit';

function SettingsPage({ dirty }: { dirty: boolean }) {
  const [leaving, setLeaving] = useState(null);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useUnsavedGuard({
    when: dirty,
    blocker,
    onBlock: (tx) => setLeaving(tx),
  });
  return <UnsavedChangesDialog transaction={leaving} onResolved={() => setLeaving(null)} />;
}
```

Or keep a custom `onBlock`. The same `blocker` shape (`state`, `proceed`, `reset`) works with any router. Do not block `?section=` changes on the settings page itself.

If the app uses a plain `BrowserRouter` (no data router, so no `useBlocker`), wrap `useNavigate()` so programmatic `navigate()` is also guarded. Search- and hash-only targets are allowed through:

```tsx
import { useState } from 'react';
import { useNavigate } from 'react-router'; // or 'react-router-dom'
import { UnsavedChangesDialog, useUnsavedGuard } from '@marcarr/settings-kit';

function SettingsPage({ dirty }: { dirty: boolean }) {
  const [leaving, setLeaving] = useState(null);
  const navigate = useNavigate();
  const { wrapNavigate } = useUnsavedGuard({
    when: dirty,
    onBlock: (tx) => setLeaving(tx),
  });
  const go = wrapNavigate(navigate);
  // Render <UnsavedChangesDialog transaction={leaving} onResolved={() => setLeaving(null)} />
  // go('/library') is blocked when dirty; go({ search: '?section=plex' }) is not.
}
```

`<Link>` clicks are not wrapped; keep a capture-phase listener or route those moves through `go`.

## Releasing a kit version

1. Bump `version` in `package.json` (and the lockfiles) in a PR into `dev`.
2. After it merges, tag the merge commit: `git tag -a settings-kit-vX.Y.Z -m "Settings kit X.Y.Z" && git push origin settings-kit-vX.Y.Z`.
3. `.github/workflows/settings-kit-release.yml` checks the tag matches `package.json`, runs typecheck, tests, build and an ESM import check, then attaches `marcarr-settings-kit-X.Y.Z.tgz` and its `.sha256` to the `settings-kit-vX.Y.Z` GitHub release (never marked Latest, never touches PyPI or GHCR).

The last published tarball is `settings-kit-v0.1.5` (part of the Marcarr 0.3.6 release). 0.1.6 is unreleased and not tagged yet.

## Changes

- 0.1.6 (unreleased): `MarcarrConnectionPanel` sets a per-row `aria-label` so a shown config key is not part of the accessible name; `AboutLink` forwards extra anchor attributes; `--kit-danger-contrast` is documented; `--kit-warning` / `--kit-warning-contrast` follow the host warning tokens; `tokens.css` yellow theme rules are opt-in under `.msk-theme-dark` / `.msk-theme-light` only. Backward compatible with 0.1.1–0.1.5. Not tagged yet.
- 0.1.5: themeable accent (`--kit-accent` and friends); optional `AboutPanel` Uptime row and `updatesHint`; `AboutLink` `onClick`; `MarcarrConnectionPanel` custom row labels; `ConfirmDialog` honours `danger`; `testing` no longer defaults to `false` on the connection panel; `TextAreaField` short-hint layout; `secretForTest` URL normalization. Backward compatible with 0.1.1–0.1.4. Tagged with Marcarr 0.3.6.
- 0.1.4: `MarcarrConnectionPanel` per-field `disabled` / `readOnly` and custom hints; Test hook may return a result; `useUnsavedGuard` `wrapNavigate` and built-in `UnsavedChangesDialog`; `PathField` `onTest`; `SecretField` Cancel; `UrlField` `relatedKey`; `aria-label` on every field; empty JSON is valid unset; `AuthPanel` uses `ConfirmDialog`; `AboutPanel` is the shared About layout; `secretForTest` masked-key rule. Backward compatible with 0.1.1–0.1.3. Tagged with Marcarr 0.3.4.
- 0.1.3: Clear on `SecretField`; `UrlField` `onTest` may return ok/message; `TextAreaField` (optional JSON mode); `SettingsShell` `error` slot; `AuthPanel` children/extra/hints; ReactNode labels; unsaved-changes guard; spacing, dirty-on-Change, page colours, and `useDraft` identity fixes. Backward compatible with 0.1.1 and 0.1.2.
- 0.1.2: `MarcarrConnectionPanel` accepts `children` and `extra` for app-specific fields; every field supports `disabled` and `readOnly` (URL Test is disabled too); `ToggleField` has an `inline` variant and `ToggleSwitch` is exported; `ModuleStatusRow` has a `pending` pill. Backward compatible with 0.1.1.
- 0.1.1: relative imports carry `.js` extensions so the built package loads under Node ESM and strict bundlers (0.1.0 only worked through bundlers that guess extensions).
- 0.1.0: first version.
