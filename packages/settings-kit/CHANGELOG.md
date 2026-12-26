# Changelog

All notable changes to `@marcarr/settings-kit`. The package is versioned
separately from Marcarr’s Python releases.

## 0.1.6 (unreleased)

Backward compatible with 0.1.1–0.1.5. Not tagged yet.

### Added

- `--kit-warning` and `--kit-warning-contrast` theme the Restart required
  badge, degraded pills, and warning dots. They fall back to the host's
  `--warn` / `--warning` / `--color-warning` (and the matching contrast
  tokens), then `#f0a04b` / `#fff`. Hosts can set the `--kit-*`
  variables directly.
- `AboutLink` accepts extra anchor attributes (`className`, `download`,
  `aria-*`, and the rest of `AnchorHTMLAttributes`) and forwards them
  onto the link. Defaults remain `target="_blank"` and `rel="noreferrer"`;
  a host class is merged with `msk-btn msk-sm`.

### Changed

- `tokens.css` applies the kit's yellow palette only under
  `.msk-theme-dark` / `.msk-theme-light` (and `.msk-root` with those
  classes). Importing the file no longer writes surface, status, or
  accent variables onto `.t-dark` / `.t-light`.
- `--kit-danger-contrast` (default `#fff`) is documented next to the
  other `--kit-*` variables in the README and `docs/SETTINGS-SPEC.md`.

### Fixed

- `MarcarrConnectionPanel` sets a per-row `aria-label` from the human
  label (a string label, or the first text in a composite label, falling
  back to URL / API key / Register key). When the visible label also
  shows a config key (Doblarr's "Show config keys"), the accessible name
  stays the human label.

## 0.1.5

Backward compatible with 0.1.1–0.1.4. The `settings-kit-v0.1.5` tag is
cut as part of the Marcarr 0.3.6 release.

### Added

- `AboutPanel` accepts an optional `uptime` (and `uptimeHint`) row,
  rendered after Version and before Updates. The row is omitted when
  `uptime` is unset, so existing apps stay unchanged. See
  `docs/SETTINGS-SPEC.md`.
- The kit accent is themeable through `--kit-accent`,
  `--kit-accent-hover`, `--kit-accent-contrast`, and `--kit-accent-soft`.
  They fall back to the host's `--accent` / `--accent-h` / `--ink`, then
  `--color-accent` / `--color-accent-700` / `--color-on-accent`, then
  Marcarr's yellow (`#f5d547`). Hosts can set the `--kit-*` variables
  directly. `tokens.css` no longer writes `--accent` onto `.t-dark` /
  `.t-light`; use `.msk-theme-dark` / `.msk-theme-light` for the kit
  yellow palette. See `docs/SETTINGS-SPEC.md`.
- `MarcarrConnectionPanel` accepts `urlLabel`, `apiKeyLabel`, and
  `registerKeyLabel`.
- `AboutPanel` accepts `updatesHint`, and each `AboutLink` may pass
  `onClick` (the link still navigates unless the handler prevents it).

### Changed

- `ConfirmDialog` honours `danger`: the confirm button uses
  `--kit-danger` (from `--bad` or `--danger`), not the accent.
  `UnsavedChangesDialog` Leave stays on the accent style.
- Unsaved-changes text uses `--kit-accent`, same as **Save changes**.

### Fixed

- `normalizeUrl` trims trailing slashes with a loop instead of `/\/+$/`,
  so a long run of slashes cannot trip a regex-complexity alert. Behaviour
  for valid URLs, invalid URLs, and an all-slash string (`|| raw`) is
  unchanged. Bullet-mask detection (`isSecretMask`) also no longer uses a
  regular expression.
- `npm run build` copies CSS with a small Node script, so the kit builds on
  Windows (the old `cp src/*.css dist/` step failed in cmd.exe). The
  published 0.1.4 tarball already contains `dist/` and is unchanged.
- `MarcarrConnectionPanel` no longer defaults `testing` to `false`, which
  hid the field's own “Testing…” state when the host omitted the prop.
- `TextAreaField` keeps its help text under the box even when the hint is
  short (`.msk-textarea-wrap` takes a full row).
- `secretForTest` treats URLs as equal after normalizing a trailing slash
  and the case of the scheme and host, so a masked key is not dropped
  when the draft only differs in those ways.

## 0.1.4

Backward compatible with 0.1.1–0.1.3. The `settings-kit-v0.1.4` tag is
cut as part of the Marcarr 0.3.4 release.

### Added

- `MarcarrConnectionPanel` accepts per-field `disabled` / `readOnly`
  (`urlDisabled`, `urlReadOnly`, `apiKeyDisabled`, `apiKeyReadOnly`,
  `registerKeyDisabled`, `registerKeyReadOnly`) plus panel-level
  `disabled` / `readOnly` that apply to every built-in field (URL, API
  key, register key, and Test). A per-field flag is combined with the
  panel-level one (either one disables).
- `useUnsavedGuard` returns `wrapNavigate(navigate)` so apps that use a
  plain `BrowserRouter` (no data router, no `useBlocker`) can guard
  programmatic `navigate()`. Search- and hash-only targets, including
  `?section=`, are not blocked. The data-router `blocker` path is
  unchanged. `isSamePageNavigation` is exported for tests and adapters.
- `PathField` accepts an optional `onTest` hook, the same shape as
  `UrlField` (`(value) => { ok, text }` / `{ ok, message }`, or void
  when the app drives `testing` / `result`). The field shows the Test
  button and status. `disabled` also disables Test. `testLabel` defaults
  to `Test`.
- `MarcarrConnectionPanel` accepts custom hint text (`hint`, `urlHint`,
  `apiKeyHint`, `registerKeyHint`). `onTest` may return `{ ok, text }` or
  `{ ok, message }` for the panel to render (same as `UrlField`). Changing
  the API key clears a hook-driven URL test result (`relatedKey`).
- `UnsavedChangesDialog` is a built-in Leave / Cancel prompt for
  `useUnsavedGuard`. `ConfirmDialog` is the themed confirm used by that
  prompt and by `AuthPanel` (which no longer calls `window.confirm()`).
- `SecretField` shows **Cancel** once it is opened for editing. Cancel
  restores the masked (or previous) value and closes the editor.
- `UrlField` accepts `relatedKey`; a hook-driven test result is cleared
  when that value changes, not only when the URL changes.
- Every field type accepts `aria-label` as its accessible name, not only
  `SecretField` and `ToggleField`.
- `AboutPanel` is the one About layout for Marcarr, FansCut, and Doblarr:
  Version, Updates (with a Check button or link), Data folder, Logs, and
  Links / Support, in that order. See `docs/SETTINGS-SPEC.md`.
- `secretForTest` implements the masked-key rule: a masked draft falls
  back to the stored secret only when the URL equals the saved URL.

### Changed

- In `json` mode, `TextAreaField` / `parseJsonText` treat empty or
  whitespace-only text as valid (unset), not an error. Format stays
  disabled while the field is empty.

## 0.1.3

Backward compatible with 0.1.1 and 0.1.2 (Doblarr and FansCut can upgrade
without changing existing props). The `settings-kit-v0.1.3` tag is cut as
part of the Marcarr 0.3.3 release.

### Added

- `SecretField` has a **Clear** button. Clicking it sets the value to `""`.
  Clicking Change or Set no longer calls `onChange` (the draft stays on the
  mask until a value is typed). Send `••••` (`SECRET_MASK`) to keep the
  stored secret, `""` to clear it, and any other string as the new secret.
  Marcarr's `ConfigBase.merge_update` follows those rules; in a SECRET_MAPS
  dict such as `ai.keys`, `""` removes that entry.
- `UrlField` `onTest` is an app-supplied hook `(value) => ok/message`. It
  may return `{ ok, text }` or `{ ok, message }` (the field shows the
  result) or be void when the app still drives the `testing` and `result`
  props, as in 0.1.1.
- `TextAreaField` is a multi-line row. Pass `json` to validate, show a
  parse error, and pretty-format with a Format button. `parseJsonText` and
  `prettyJson` are exported.
- `SettingsShell` accepts an `error` slot for load and save errors.
- `AuthPanel` accepts `children` and `extra` (like `MarcarrConnectionPanel`),
  plus `hint` and `adminHint`.
- Field labels (`SecretField`, `ToggleField`, and the others) accept a
  `ReactNode`. Pass `aria-label` when the label is not a plain string.
- `useUnsavedGuard({ when, onBlock, blocker })` warns before unload and
  calls `onBlock` when a router-agnostic `blocker` trips. The kit does not
  depend on react-router; the README has a v6/v7/v8 `useBlocker` adapter.

### Fixed

- Stacked `SettingsSection`s have spacing between them.
- Clicking Change on a secret no longer marks the page dirty until a value
  is typed.
- `.msk-page` sets `background` and `color` from the theme tokens.
- `useDraft` no longer resets when `loaded` is a new object with the same
  values. Compare is by deep value, or pass `{ version }` to replace the
  draft only when that key changes.

## 0.1.2

Backward compatible with 0.1.1 (Doblarr and FansCut can upgrade without
changing existing props). The `settings-kit-v0.1.2` tag is cut as part of
the Marcarr 0.3.3 release.

### Added

- `MarcarrConnectionPanel` accepts `children` and `extra`, rendered inside
  the Marcarr section after status and module rows, for app-specific fields
  such as a register toggle, the app address, and a timeout.
- `disabled` and `readOnly` on `Field`, `TextField`, `SecretField`,
  `NumberField`, `ToggleField`, `SelectField`, `PathField`, and `UrlField`.
  Styles use the theme tokens. `UrlField` also disables the Test button when
  `disabled` is set; `SecretField` disables Change / Set; `PathField`
  disables Copy path. Omitting `onChange` on `PathField` is still
  display-only, as in 0.1.1.
- `ToggleField` `inline`: the switch has no label column, and `label` is
  used as `aria-label`. `ToggleSwitch` is the same bare switch and requires
  `aria-label` when no `label` is passed.
- `ModuleStatusRow` `pending` pill (requested, awaiting approval, for
  example an AI cost gate), coloured with the `--pending` token. The spec
  pill set is `on`, `pending`, `blocked`, `degraded`, `off`. `effective`
  remains a green **Effective** alias of `on`.

## 0.1.1

Relative imports carry `.js` extensions so the built package loads under
Node ESM and strict bundlers (0.1.0 only worked through bundlers that guess
extensions).

## 0.1.0

First version: settings shell, fields, Auth and Marcarr panels, and theme
tokens.
