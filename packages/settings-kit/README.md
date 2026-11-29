# @marcarr/settings-kit

Shared settings page chrome, fields, and theme tokens for [Marcarr](https://github.com/jhd3197/marcarr), FansCut, and Doblarr. The three settings pages should look the same; Marcarr's is the reference.

See [docs/SETTINGS-SPEC.md](../../docs/SETTINGS-SPEC.md) for the section order and naming the apps must follow.

## Install

This package is not on the public npm registry. Install a tagged tarball (no extra credentials):

```sh
npm install https://github.com/jhd3197/marcarr/releases/download/settings-kit-v0.1.0/marcarr-settings-kit-0.1.0.tgz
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
