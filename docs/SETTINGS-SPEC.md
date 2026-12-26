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
  not. Warn before unload if there are unsaved changes. Also block in-app
  navigation (a link to another page in the app) with `useUnsavedGuard` and
  your router’s blocker; see the kit README for a react-router `useBlocker`
  adapter. Show the kit’s `UnsavedChangesDialog` (not `window.confirm()`)
  when that guard fires. With a plain `BrowserRouter` (no data router /
  `useBlocker`), wrap `useNavigate()` with `wrapNavigate` so programmatic
  `navigate()` is also guarded. Do not block moving between `?section=`
  values on the settings page: one draft is shared across sections, and the
  sticky save bar still holds unsaved work.
- **Error slot:** pass load or save errors to `SettingsShell`’s `error` prop
  so they appear in the shell. A failed save keeps the draft dirty.

Do not invent a second tab style, a different save button, or a different
dirty-state label.

The query string uses `?section=<id>`. If a link still has `?tab=`, treat it
as an alias (`sectionFromSearch` / `searchWithSection` in the kit).

## Theme

Use the kit tokens (`@marcarr/settings-kit/tokens.css`) or the same CSS
variables Marcarr already sets on `.t-dark` / `.t-light`. Fonts are DM Sans,
DM Mono, and Outfit, with a system-ui fallback.

Kit chrome that uses an accent (toggles, primary buttons including **Save
changes** and **Leave**, focus rings, unsaved-changes text, and the
narrow-screen active section underline) is coloured with `--kit-accent`,
`--kit-accent-hover`, and `--kit-accent-contrast`. Those resolve in this
order: a `--kit-*` value the host set, then the host's `--accent` /
`--accent-h` / `--ink` (what Marcarr sets), then `--color-accent` /
`--color-accent-700` / `--color-on-accent` (what Doblarr sets), then
Marcarr's yellow (`#f5d547`) and ink (`#171b20`). `--kit-accent-soft` is a
translucent tint of the accent, for host chrome such as a star-the-repo
card border.

Do not hard-code a second accent on kit controls. A host with its own
accent can override just the kit:

```css
.msk-page, .msk-dialog-backdrop {
  --kit-accent: var(--color-accent);
  --kit-accent-hover: var(--color-accent-700);
  --kit-accent-contrast: var(--color-on-accent);
}
```

Or set `--accent` (and `--accent-h`, `--ink`) on a parent; the chain
picks those up. Destructive confirms use `--kit-danger` (from `--bad`
or `--danger`, then `#f0706a`) and `--kit-danger-contrast` (default
`#fff`). The Restart required badge, degraded pills, and warning dots
use `--kit-warning` (from `--warn`, then `--warning`, then
`--color-warning`, then `#f0a04b`) and `--kit-warning-contrast` (from
`--warn-contrast`, then `--warning-contrast`, then `--color-on-warning`,
then `#fff`). The kit does not paint those with a raw `--warn` that
would override the host.

Importing `tokens.css` does not write any theme variables onto
`.t-dark` / `.t-light`, so a host that reuses those class names keeps
its own colours, including its warning and accent. Add
`.msk-theme-dark` or `.msk-theme-light` only when you want the kit
file's yellow palette.

## Fields

Use the kit field components, not a one-off row layout:

| Kind | Component | Notes |
| --- | --- | --- |
| Label + control row | `Field` | 190px label, control on the right |
| Text | `TextField` | `disabled` and `readOnly` mute the control (token colour, default cursor). Accepts `aria-label` |
| Secret | `SecretField` | Masked as `••••` until Change / Set; Clear sets `""`. Cancel (once editing) restores the masked value and closes the editor. Clicking Change does not mark the draft dirty until a value is typed. A reload or Discard closes the editor. `disabled` / `readOnly` disable Change, Set, Clear and Cancel. Labels accept a `ReactNode`. Every field type accepts `aria-label` as its accessible name |
| Number | `NumberField` | `disabled` and `readOnly` as on Text. Accepts `aria-label` |
| Toggle | `ToggleField` | Pass `inline` for a switch with no label column (uses `label` / `aria-label`). `ToggleSwitch` is the same bare switch, and requires `aria-label` when no `label` is passed. Labels accept a `ReactNode` |
| Select | `SelectField` | `disabled` and `readOnly` (read-only uses `disabled` on the native `<select>`). Accepts `aria-label` |
| Path | `PathField` | Monospace; optional Copy path. Optional `onTest` (same shape as `UrlField`) shows a Test button and status. `disabled` also disables Copy path and Test. Omitting `onChange` is still display-only, as in 0.1.1. Accepts `aria-label` |
| URL + test | `UrlField` | Test button and a green/red status. `onTest` is an app-supplied hook (not only Marcarr’s test endpoint) and may return `{ ok, text }` or `{ ok, message }` for the field to render. `disabled` also disables Test. Pass `relatedKey` (for example the API key) so a hook-driven result is cleared when that value changes, not only when the URL changes. Accepts `aria-label` |
| Two- or three-way choice | `Segmented` | Use this for **2–3** options |
| Four or more choices | `SelectField` | Use a dropdown, not a segmented control, when there are **4 or more** options |
| Multi-line / JSON | `TextAreaField` | Optional `json` mode validates, shows a parse error, and pretty-formats. Empty or whitespace-only text is valid (unset), not an error. Accepts `aria-label` |
| Section heading | `SettingsSection` | |
| Card | `SettingsCard` | |

Secrets that come back from the API as `••••` (`SECRET_MASK`) must be sent
back unchanged unless the user typed a new value or pressed Clear.

The server distinguishes an unchanged secret from a cleared one:

- **`••••`** — leave the stored secret as it is. Marcarr’s
  `ConfigBase.merge_update` keeps the stored value when it receives the mask.
- **`""`** — clear it. Only send this after Clear (an emptied Change box is
  not a clear). A `Secret()` field is stored empty; in a SECRET_MAPS dict
  such as `ai.keys`, that entry is removed.
- **Any other string** — the new secret.

## Save and restart semantics

- **One draft for the whole page.** Switching sections keeps unsaved edits;
  the save bar counts every section. `useDraft` in the kit tracks this.
- **Save sends only the changed sections** (a partial update, for example
  `PUT /api/v1/settings` with `{ "plex": {...} }` in Marcarr). The server
  merges it into the stored config and returns the effective settings; the
  page replaces both the draft and the saved copy with that response.
- **Secrets:** `••••` means "keep the stored one". Send `""` only after
  Clear. An emptied Change box is not a clear (Change does not dirty the
  draft until a value is typed).
- **Discard** resets the draft to the last saved copy and closes any open
  secret editors. Leaving the page with a dirty draft triggers the browser's
  unload warning and should be blocked for in-app navigation
  (`useUnsavedGuard`, including `wrapNavigate` when there is no data-router
  blocker, and the built-in `UnsavedChangesDialog` Leave / Cancel prompt).
- **Errors:** pass load and save errors to `SettingsShell`’s `error` slot. A
  failed save keeps the draft dirty and shows the server's message; nothing
  is half-applied on the page. `useDraft` does not reset when the loaded
  object is only a new identity with the same values (or pass `{ version }`).
- **Restart required:** settings apply live by default. If the server says a
  saved change only takes effect after a restart (listen host/port, data
  folder, worker count, and similar), pass `restartRequired` to
  `SettingsShell` so the header shows the **Restart required** badge until the
  process restarts. Marcarr currently applies every field live and never shows
  the badge.
- **Test connection** buttons (`UrlField`, and `PathField` when you pass
  `onTest`) test the draft value without saving it. Pass your own `onTest`
  hook (a Radarr/Sonarr/Plex check, or a folder check, not only Marcarr’s).
  Fall back to the stored secret when the draft is still `••••` **only
  if the URL equals the saved URL**. If the URL changed, do not send the
  stored key to the new host (treat it as empty). If the user pressed
  Clear, test with an empty secret (do not put the stored one back). The
  kit’s `secretForTest(draftSecret, { savedSecret, draftUrl, savedUrl })`
  helper implements this rule.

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
| 4 | `connections` | Connections | An app’s **own** Plex, Radarr, Sonarr (and similar) servers. Doblarr keeps its Plex/Radarr/Sonarr and speech services here. This is not Marcarr’s Plex. |
| 5 | `sources` | Sources | FansCut: Plex (and other libraries) that FansCut reads, not Marcarr’s own server |
| 6 | `plex` | Plex | **Marcarr’s own Plex server and libraries only.** An app’s Plex connection does not go here; it belongs under Connections (or Sources, for FansCut). |
| 7 | `plex-labels` | Plex labels | Marcarr and Doblarr (`plexlabels` is accepted as a legacy id; new code uses `plex-labels`) |
| 8 | `analysis` | Analysis | Marcarr |
| 9 | `ai` | AI | Marcarr and FansCut |
| 10 | `tags` | Tags | Marcarr and FansCut |
| 11 | *app feature sections* | (see below) | Keep each app’s own ids; place them here, after the shared ones above and before Advanced |
| 12 | `advanced` | Advanced | Defined slot **just before** Notifications / Backup / About. Doblarr’s Advanced section lives here (not at the end of the page). Omit the section if the app has no advanced settings. |
| 13 | `notify` | Notifications | Webhooks and similar |
| 14 | `backup` | Backup | Export/import, where the app has it. Immediately before About. |
| 15 | `about` | About | **Every app, always last.** Rendered with `AboutPanel` only: Version, optional Uptime, Updates (with Check), Data folder, Logs, Links / Support, in that order. |

App-specific feature sections stay in a stable order inside slot 11:

- **Marcarr:** `faces` (Faces), `places` (Named places), `apps` (Connected apps).
- **FansCut:** `output` (Output), `plex-out` (Add to Plex), `render` (Rendering),
  `cut` (Cut defaults), `markers` (Markers), `posters` (Posters),
  `auto` (Automation), `data` (Filler data), `system` (Caches & network).
- **Doblarr:** `research` (Research), `discovery` (Discovery), `speech` (Transcript),
  `translate` (Translation), `voices` (Voices), `audio` (Timing & mix),
  `adaptive` (Envelopes), `hardware` (Hardware), `decisions` (Decisions),
  `output` (Output), `queue` (Queue & storage). `advanced` is not a feature
  slot: it uses the shared Advanced slot (12) just before Notifications /
  Backup / About.

The `AuthPanel` and `MarcarrConnectionPanel` components implement the Access
and Marcarr sections. `AuthPanel` also accepts `children`, `extra`, `hint`
and `adminHint`. Renewing an admin key or revoking a key uses the kit’s
`ConfirmDialog`, not `window.confirm()`. Destructive or expensive actions
on the settings page (new admin key, new or removed app key, webhook
secret or removal, costly-module approval) use `ConfirmDialog` as well.
Put Marcarr’s own API keys in Connected apps (`apps`),
which already exists; an `access` section is optional there.

`MarcarrConnectionPanel` covers URL, API key, optional register key, Test,
status, and module rows. Pass custom hint text with `hint` (under the URL,
or under every field whose per-field hint is unset), `urlHint`,
`apiKeyHint`, and `registerKeyHint`. Custom row labels (`urlLabel`,
`apiKeyLabel`, `registerKeyLabel`) may include a config key for “Show
config keys”; the panel still sets each input’s `aria-label` to the
human label so the key is not part of the accessible name. The Test hook (`onTest`) may return
`{ ok, text }` or `{ ok, message }` for the panel to render; changing the
API key also clears a hook-driven result. Pass app-specific fields such as
a register toggle, the app address, and a timeout as `children` or `extra`;
they render inside the same section, after the module rows. Do not put
those fields in a second card below the panel. Env-locked or otherwise
fixed values use per-field
`urlDisabled` / `urlReadOnly`, `apiKeyDisabled` / `apiKeyReadOnly`, and
`registerKeyDisabled` / `registerKeyReadOnly`, or panel-level `disabled` /
`readOnly` to apply to every built-in field.

**Connections vs Plex.** An app’s own Plex, Radarr or Sonarr server is a
Connections row (or a Sources row in FansCut). The shared `plex` section is
only Marcarr’s own Plex server. Naming a Doblarr or FansCut Plex URL
section “Plex” would collide with that meaning.

**About and Backup.** Every app ends with **About** (`about`), rendered
with the kit’s `AboutPanel`. This is the only About layout for Marcarr,
FansCut, and Doblarr. The rows, in this order, are:

1. **Version** — the running version, plus an optional hint.
2. **Uptime** — optional. How long the process has been running, or when
   it started. Pass `uptime` (and optional `uptimeHint`) on `AboutPanel`.
   Omit the row when the app has no such value; do not invent a second
   place for it.
3. **Updates** — status text and a **Check** control. Prefer
   `onCheckUpdates` when the app has an updates API; otherwise pass
   `updatesHref` (for example GitHub Releases) so Check is a link.
4. **Data folder** — the data-directory path, with an optional Copy path
   button.
5. **Logs** — open / download buttons and/or a logs path.
6. **Links / Support** — source, docs, and a short support / star prompt
   (for example “Star on GitHub”). Each `AboutLink` may pass `onClick`
   and any other anchor attributes (`className`, `download`, `aria-*`);
   they are forwarded onto the link. Do not invent a separate “Star the
   repo” card or a different Support row.

If the app can export or import a backup, a **Backup** (`backup`) section
sits immediately before About. Do not fold About into Backup, and do not
end the sidebar on Advanced.

**Choices.** Use `Segmented` when a field has two or three options (theme,
clock, language when there are only a few, a 1 / 2 / 4 concurrency
control). Use `SelectField` (a dropdown) when there are four or more.

## Adoption (FansCut and Doblarr)

1. Depend on a tagged kit:  
   `npm install https://github.com/jhd3197/marcarr/releases/download/settings-kit-v0.1.5/marcarr-settings-kit-0.1.5.tgz`  
   (The last published tarball is `settings-kit-v0.1.5`, cut as part of the
   Marcarr 0.3.6 release. 0.1.6 lives in this repo’s `packages/settings-kit`
   folder and is backward compatible, but is not tagged yet.)
2. Import `tokens.css` (or confirm the host already uses the same variables)
   and `settings.css`. Add `.msk-theme-dark` or `.msk-theme-light` only
   when you want the kit file’s yellow palette; otherwise keep your own
   tokens and do not rely on `.t-dark` / `.t-light` from the kit file.
3. Wrap the settings page in `SettingsShell`. Switch `?tab=` / hash
   navigation to `?section=`.
4. Replace one-off field rows with the kit field components, including
   secrets and Test connection.
5. Rename section labels and ids to match the table above, and reorder the
   sidebar so shared sections come first (General, Access, Marcarr,
   Connections/Sources/Plex, …, Advanced, Notifications, Backup, About).
   Every app must have About last. Put the app’s own Plex/Radarr/Sonarr
   under Connections, not under `plex`.
6. Render Marcarr’s module list with `ModuleStatusRow` (`on` / `pending` /
   `blocked` / `degraded` / `off`), not a free-text status. `effective` still
   works as an alias of `on`.
7. Keep app-specific fields and copy; only the chrome, tokens, field
   controls, and section names have to match.
