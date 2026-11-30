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
 * key was cleared. Any other draft is used as-is. URL equality ignores a
 * trailing slash and the case of the scheme and host.
 */
/** Compare two URLs ignoring trailing slashes and the case of the scheme and host. */
export function urlsMatch(a: string, b: string): boolean {
  return normalizeUrl(a) === normalizeUrl(b);
}

export function normalizeUrl(s: string): string {
  const raw = s.trim();
  if (!raw) return '';
  try {
    const u = new URL(raw);
    const protocol = u.protocol.toLowerCase();
    const host = u.hostname.toLowerCase();
    const port = u.port ? `:${u.port}` : '';
    let path = u.pathname || '/';
    if (path.length > 1 && path.endsWith('/')) path = path.slice(0, -1);
    return `${protocol}//${host}${port}${path}${u.search}${u.hash}`;
  } catch {
    // Strip trailing slashes without a regex: /\/+$/ on uncontrolled input
    // was flagged as a polynomial-time pattern (CodeQL js/polynomial-redos).
    let trimmed = raw;
    while (trimmed.endsWith('/')) trimmed = trimmed.slice(0, -1);
    return trimmed || raw;
  }
}

/** True when the value is a bullet mask (•••• or any run of •), not a real secret. */
export function isSecretMask(s: string): boolean {
  if (!s) return false;
  for (let i = 0; i < s.length; i++) {
    if (s[i] !== '•') return false;
  }
  return true;
}

export function secretForTest(
  draftSecret: string,
  opts: { savedSecret?: string; draftUrl: string; savedUrl: string },
): string {
  if (!draftSecret) return '';
  if (isSecretMask(draftSecret)) {
    if (urlsMatch(opts.draftUrl, opts.savedUrl)) return opts.savedSecret ?? '';
    return '';
  }
  return draftSecret;
}
