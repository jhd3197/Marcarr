# Settings page spec

Marcarr, FansCut, and Doblarr must use the same settings chrome and the same
section names, so the three pages look and feel like one product. The
implementation lives in `@marcarr/settings-kit` (`packages/settings-kit` in
this repo). Marcarr's settings page is the reference.

## Chrome

Every settings page is a `SettingsShell`:

- **Header:** the title “Settings”, and a **Restart required** badge when a
  saved change needs the process to be restarted.
- **Sidebar** of section names (a horizontal strip on a narrow screen, same
  labels). The active section is `aria-current="page"`.
- **Main column** (max width 860px) with one section at a time.
- **Sticky save bar** at the bottom: “Unsaved changes” / Discard / Save
  changes when the draft is dirty; “All changes saved” / Saved when it is
  not. Warn before unload if there are unsaved changes.

Do not invent a second tab style, a different save button, or a different
dirty-state label.

The query string uses `?section=<id>`. If a link still has `?tab=`, treat it
as an alias (`sectionFromSearch` / `searchWithSection` in the kit).

## Theme

Use the kit tokens (`@marcarr/settings-kit/tokens.css`) or the same CSS
variables Marcarr already sets on `.t-dark` / `.t-light`. Fonts are DM Sans,
DM Mono, and Outfit, with a system-ui fallback. The accent is the shared
yellow (`#f5d547`). Do not introduce a second palette on the settings page.

## Fields

Use the kit field components, not a one-off row layout:

| Kind | Component | Notes |
| --- | --- | --- |
| Label + control row | `Field` | 190px label, control on the right |
| Text | `TextField` | `disabled` and `readOnly` mute the control (token colour, default cursor) |
| Secret | `SecretField` | Masked as `••••` until Change / Set; a reload or Discard closes the editor. `disabled` / `readOnly` disable Change and Set |
| Number | `NumberField` | `disabled` and `readOnly` as on Text |
| Toggle | `ToggleField` | Pass `inline` for a switch with no label column (uses `label` as `aria-label`). `ToggleSwitch` is the same bare switch, and requires `aria-label` when no `label` is passed |
| Select | `SelectField` | `disabled` and `readOnly` (read-only uses `disabled` on the native `<select>`) |
| Path | `PathField` | Monospace; optional Copy path. `disabled` also disables Copy path. Omitting `onChange` is still display-only, as in 0.1.1 |
| URL + test | `UrlField` | Test button and a green/red status. `disabled` also disables Test |
| Two- or three-way choice | `Segmented` | |
| Section heading | `SettingsSection` | |
| Card | `SettingsCard` | |

Secrets that come back from the API as `••••` must be sent back unchanged
unless the user typed a new value.

## Save and restart semantics

- **One draft for the whole page.** Switching sections keeps unsaved edits;
  the save bar counts every section. `useDraft` in the kit tracks this.
- **Save sends only the changed sections** (a partial update, for example
  `PUT /api/v1/settings` with `{ "plex": {...} }` in Marcarr). The server
  merges it into the stored config and returns the effective settings; the
  page replaces both the draft and the saved copy with that response.
- **Secrets:** a value that comes back as `••••` (or an emptied secret box)
  means "keep the stored one". Send it unchanged, never an empty string, unless
  the field has an explicit Clear action.
- **Discard** resets the draft to the last saved copy and closes any open
  secret editors. Leaving the page with a dirty draft triggers the browser's
  unload warning.
- **Errors:** a failed save keeps the draft dirty and shows the server's
  message; nothing is half-applied on the page.
- **Restart required:** settings apply live by default. If the server says a
  saved change only takes effect after a restart (listen host/port, data
  folder, worker count, and similar), pass `restartRequired` to
  `SettingsShell` so the header shows the **Restart required** badge until the
  process restarts. Marcarr currently applies every field live and never shows
  the badge.
- **Test connection** buttons (`UrlField`) test the draft value without
  saving it, falling back to the stored secret when the secret box is empty.

## Module status

Rows for a module (what Marcarr reports, or what an app needs from Marcarr)
use `ModuleStatusRow` with one of this pill set:

| Status | Pill | When |
| --- | --- | --- |
| `on` | green **On** | The module is running as configured |
| `pending` | blue **Pending** | Requested, waiting on approval (for example an AI cost gate) |
| `blocked` | red **Blocked** | It cannot run (missing dependency, forced off) |
| `degraded` | amber **Degraded** | It runs, but not fully (for example a missing model) |
| `off` | muted **Off** | Turned off on purpose |

`effective` is still accepted as an alias of `on` and renders as a green **Effective**
pill, so 0.1.1 callers keep working. Prefer `on` in new code.

A short reason sits next to the pill (“Needs AI”, “Models missing”,
“Waiting for approval in Marcarr”).

## Section order and ids

Each app shows only the sections it has, but **in this relative order**,
using these ids and labels when the concept exists. Do not rename a shared
section (for example do not call General “Preferences”, or Marcarr
“Connection”).

| Order | `id` | Label | Who |
| ---: | --- | --- | --- |
| 1 | `general` | General | All three (theme, language, clock, and app-wide defaults) |
| 2 | `access` | Access | Apps that expose an admin key or API keys on the settings page |
| 3 | `marcarr` | Marcarr | FansCut and Doblarr: URL, API key, test, module status |
| 4 | `connections` | Connections | Doblarr: Radarr, Sonarr, Plex, speech services |
| 5 | `sources` | Sources | FansCut: Plex (and other libraries) |
| 6 | `plex` | Plex | Marcarr’s own Plex server and libraries |
| 7 | `plex-labels` | Plex labels | Marcarr and Doblarr (`plexlabels` is accepted as a legacy id; new code uses `plex-labels`) |
| 8 | `analysis` | Analysis | Marcarr |
| 9 | `ai` | AI | Marcarr and FansCut |
| 10 | `tags` | Tags | Marcarr and FansCut |
| 11 | *app feature sections* | (see below) | Keep each app’s own ids; place them here, after the shared ones above and before Notifications |
| 12 | `notify` | Notifications | Webhooks and similar |
| 13 | `backup` | Backup and About | Export/import, version, logs, data folder; always last |

App-specific feature sections stay in a stable order inside slot 11:

- **Marcarr:** `faces` (Faces), `places` (Named places), `apps` (Connected apps).
- **FansCut:** `output` (Output), `plex-out` (Add to Plex), `render` (Rendering),
  `cut` (Cut defaults), `markers` (Markers), `posters` (Posters),
  `auto` (Automation), `data` (Filler data), `system` (Caches & network).
- **Doblarr:** `research` (Research), `discovery` (Discovery), `speech` (Transcript),
  `translate` (Translation), `voices` (Voices), `audio` (Timing & mix),
  `adaptive` (Envelopes), `hardware` (Hardware), `decisions` (Decisions),
  `output` (Output), `queue` (Queue & storage), `advanced` (Advanced).

The `AuthPanel` and `MarcarrConnectionPanel` components implement the Access
and Marcarr sections. Put Marcarr’s own API keys in Connected apps (`apps`),
which already exists; an `access` section is optional there.

`MarcarrConnectionPanel` covers URL, API key, optional register key, Test,
status, and module rows. Pass app-specific fields such as a register toggle,
the app address, and a timeout as `children` or `extra`; they render inside
the same section, after the module rows. Do not put those fields in a second
card below the panel.

## Adoption (FansCut and Doblarr)

1. Depend on a tagged kit:  
   `npm install https://github.com/jhd3197/marcarr/releases/download/settings-kit-v0.1.2/marcarr-settings-kit-0.1.2.tgz`  
   (The `settings-kit-v0.1.2` tag is cut as part of the Marcarr 0.3.3 release.
   Until then, 0.1.1 remains the last published tarball; this repo’s UI uses
   the local `packages/settings-kit` folder.)
2. Import `tokens.css` (or confirm the host already uses the same variables)
   and `settings.css`.
3. Wrap the settings page in `SettingsShell`. Switch `?tab=` / hash
   navigation to `?section=`.
4. Replace one-off field rows with the kit field components, including
   secrets and Test connection.
5. Rename section labels and ids to match the table above, and reorder the
   sidebar so shared sections come first (General, Access, Marcarr,
   Connections/Sources/Plex, …, Notifications, Backup and About).
6. Render Marcarr’s module list with `ModuleStatusRow` (`on` / `pending` /
   `blocked` / `degraded` / `off`), not a free-text status. `effective` still
   works as an alias of `on`.
7. Keep app-specific fields and copy; only the chrome, tokens, field
   controls, and section names have to match.
