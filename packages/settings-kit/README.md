# @marcarr/settings-kit

Shared settings page chrome, fields, and theme tokens for [Marcarr](https://github.com/jhd3197/marcarr), FansCut, and Doblarr. The three settings pages should look the same; Marcarr's is the reference.

See [docs/SETTINGS-SPEC.md](../../docs/SETTINGS-SPEC.md) for the section order and naming the apps must follow.

## Install

This package is not on the public npm registry. Install a tagged tarball (no extra credentials):

```sh
npm install https://github.com/jhd3197/marcarr/releases/download/settings-kit-v0.1.2/marcarr-settings-kit-0.1.2.tgz
```

Pin the tag you want. In the Marcarr repo itself, the UI depends on the local folder:

```json
"@marcarr/settings-kit": "file:../packages/settings-kit"
```

## Use

```tsx
import { SettingsShell, SettingsSection, UrlField, SecretField, useDraft, sectionFromSearch, searchWithSection } from '@marcarr/settings-kit';
import '@marcarr/settings-kit/tokens.css';
import '@marcarr/settings-kit/settings.css';

const SECTIONS = [
  { id: 'general', label: 'General' },
  { id: 'marcarr', label: 'Marcarr' },
];
```

Wrap the page in `SettingsShell` (sidebar, header, sticky save bar, optional restart badge). Put each section's fields in `SettingsSection`. Import `tokens.css` if the host app does not already define the same CSS variables (Marcarr does, in `ui/src/styles/base.css`).

Peer dependencies: `react` and `react-dom` >= 18.

## Releasing a kit version

1. Bump `version` in `package.json` (and the lockfiles) in a PR into `dev`.
2. After it merges, tag the merge commit: `git tag -a settings-kit-vX.Y.Z -m "Settings kit X.Y.Z" && git push origin settings-kit-vX.Y.Z`.
3. `.github/workflows/settings-kit-release.yml` checks the tag matches `package.json`, runs typecheck, tests, build and an ESM import check, then attaches `marcarr-settings-kit-X.Y.Z.tgz` and its `.sha256` to the `settings-kit-vX.Y.Z` GitHub release (never marked Latest, never touches PyPI or GHCR).

The `settings-kit-v0.1.2` tarball is published when that tag is pushed (part of the Marcarr 0.3.3 release). Until then, depend on this folder or stay on 0.1.1.

## Changes

- 0.1.2: `MarcarrConnectionPanel` accepts `children` and `extra` for app-specific fields; every field supports `disabled` and `readOnly` (URL Test is disabled too); `ToggleField` has an `inline` variant and `ToggleSwitch` is exported; `ModuleStatusRow` has a `pending` pill. Backward compatible with 0.1.1.
- 0.1.1: relative imports carry `.js` extensions so the built package loads under Node ESM and strict bundlers (0.1.0 only worked through bundlers that guess extensions).
- 0.1.0: first version.
