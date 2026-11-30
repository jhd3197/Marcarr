import type { ReactNode } from 'react';

/** One entry in the settings sidebar. `id` is also the `?section=` query value. */
export type SettingsSectionDef = {
  id: string;
  label: string;
};

export type TestConnectionResult = {
  ok: boolean;
  text: string;
};

/** What an `onTest` hook may return (either `text` or `message` is shown). */
export type UrlTestResult = {
  ok: boolean;
  text?: string;
  message?: string;
};

/** How a module currently runs, as the host should describe it. */
/** `effective` is a 0.1.1 alias of `on` and still renders as Effective. */
export type ModuleRunStatus = 'effective' | 'on' | 'pending' | 'blocked' | 'degraded' | 'off';

export type ModuleRow = {
  name: string;
  label?: string;
  status: ModuleRunStatus;
  /** Short explanation, especially for blocked or degraded. */
  reason?: string;
};

export type ApiKeyRow = {
  id: string;
  name: string;
  scopes?: string[];
  created?: string;
  lastUsed?: string;
};

export type ScopeOption = {
  id: string;
  label: string;
};

export type SettingsShellProps = {
  title?: string;
  sections: SettingsSectionDef[];
  active: string;
  onSelect: (id: string) => void;
  dirty: boolean;
  saving?: boolean;
  onSave: () => void;
  onDiscard: () => void;
  /** Shown in the header when a saved change needs a process restart. */
  restartRequired?: boolean;
  restartLabel?: string;
  /** Load or save error, shown in the shell (keeps the draft as it is). */
  error?: ReactNode;
  children: ReactNode;
  className?: string;
};

/** The mask Marcarr's settings API uses for an unchanged stored secret. */
export const SECRET_MASK = '••••';

/**
 * Resolve a masked secret for a test or save.
 *
 * A mask (`••••` or any run of bullets) falls back to `savedSecret` only when
 * `draftUrl` equals `savedUrl`. If the URL changed, the stored key is not
 * sent to the new host (the function returns `""`). An empty draft means the
 * key was cleared. Any other draft is used as-is.
 */
export function secretForTest(
  draftSecret: string,
  opts: { savedSecret?: string; draftUrl: string; savedUrl: string },
): string {
  if (!draftSecret) return '';
  if (/^•+$/.test(draftSecret)) {
    if (opts.draftUrl === opts.savedUrl) return opts.savedSecret ?? '';
    return '';
  }
  return draftSecret;
}
