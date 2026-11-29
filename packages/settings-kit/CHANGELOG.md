# Changelog

All notable changes to `@marcarr/settings-kit`. The package is versioned
separately from Marcarr’s Python releases.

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
