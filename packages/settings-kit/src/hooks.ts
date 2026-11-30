import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

type SectionPatch<T, K extends keyof T> = T[K] extends Record<string, unknown>
  ? Partial<T[K]>
  : T[K];

/** A blocked in-app navigation: proceed (leave) or reset (stay). */
export type UnsavedGuardTransaction = {
  proceed: () => void;
  reset: () => void;
};

/**
 * A router blocker. react-router v6.4+, v7 and v8 `useBlocker()` returns this
 * shape (`state`, `proceed`, `reset`). The kit does not depend on react-router.
 */
export type UnsavedGuardBlocker = {
  state: 'unblocked' | 'blocked' | 'proceeding';
  proceed?: () => void;
  reset?: () => void;
};

export type UseUnsavedGuardOptions = {
  when: boolean;
  /** Called when in-app navigation is blocked. The browser unload prompt is separate. */
  onBlock?: (tx: UnsavedGuardTransaction) => void;
  /** Pass your router's blocker, e.g. the return value of react-router `useBlocker`. */
  blocker?: UnsavedGuardBlocker | null;
};

/**
 * A navigate-like function (react-router `navigate`, or any `(to, options?)`
 * / history-delta wrapper). The kit does not depend on react-router.
 */
export type NavigateLike = {
  (to: number): void;
  (to: unknown, options?: unknown): void;
};

export type WrapNavigate = <T extends NavigateLike>(navigate: T) => T;

/**
 * True when `to` stays on this page (search/hash only, including `?section=`).
 * A history delta (`navigate(-1)`) is not same-page.
 */
export function isSamePageNavigation(to: unknown): boolean {
  if (typeof to === 'number') return false;
  if (typeof to === 'string') {
    const s = to.trim();
    if (s === '' || s.startsWith('?') || s.startsWith('#')) return true;
    try {
      const url = new URL(s, window.location.href);
      return url.origin === window.location.origin && url.pathname === window.location.pathname;
    } catch {
      return false;
    }
  }
  if (to && typeof to === 'object') {
    const loc = to as { pathname?: string };
    if (loc.pathname == null || loc.pathname === '') return true;
    try {
      const url = new URL(loc.pathname, window.location.href);
      return url.origin === window.location.origin && url.pathname === window.location.pathname;
    } catch {
      return loc.pathname === window.location.pathname;
    }
  }
  return false;
}

function callNavigate(navigate: NavigateLike, to: unknown, options?: unknown) {
  if (typeof to === 'number') navigate(to);
  else navigate(to, options);
}

/**
 * Warns before unload when `when` is true. For in-app navigation, pass a
 * router-agnostic `blocker` and `onBlock` (data routers / `useBlocker`).
 * For a plain `BrowserRouter` (no `useBlocker`), wrap `useNavigate()` with
 * the returned `wrapNavigate` so programmatic `navigate()` is also guarded.
 * This package does not depend on react-router; see the README for adapters.
 */
export function useUnsavedGuard({ when, onBlock, blocker }: UseUnsavedGuardOptions): {
  wrapNavigate: WrapNavigate;
} {
  useEffect(() => {
    if (!when) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [when]);

  const onBlockRef = useRef(onBlock);
  onBlockRef.current = onBlock;
  const prevState = useRef(blocker?.state);

  useEffect(() => {
    const state = blocker?.state;
    const was = prevState.current;
    prevState.current = state;
    if (!blocker || state !== 'blocked' || was === 'blocked') return;
    const tx: UnsavedGuardTransaction = {
      proceed: () => blocker.proceed?.(),
      reset: () => blocker.reset?.(),
    };
    onBlockRef.current?.(tx);
  }, [blocker]);

  const whenRef = useRef(when);
  whenRef.current = when;

  const wrapNavigate = useCallback<WrapNavigate>((navigate) => {
    const guarded = ((to: unknown, options?: unknown) => {
      if (!whenRef.current || isSamePageNavigation(to)) {
        callNavigate(navigate, to, options);
        return;
      }
      const tx: UnsavedGuardTransaction = {
        proceed: () => callNavigate(navigate, to, options),
        reset: () => {},
      };
      onBlockRef.current?.(tx);
    }) as typeof navigate;
    return guarded;
  }, []);

  return { wrapNavigate };
}

export type UseDraftOptions = {
  /**
   * When set, the draft is replaced only when this value changes (Object.is).
   * When omitted, the draft is replaced when `loaded` changes by deep value
   * (`JSON.stringify`), not when it is only a new object with the same contents.
   */
  version?: unknown;
};

/**
 * One in-memory draft of a settings document, keyed by section.
 * `set(section, patch)` merges an object patch into that section (same
 * pattern Marcarr's settings page uses). `reset` bumps when the draft is
 * replaced so uncontrolled secret fields can close their editors.
 */
export function useDraft<T extends object>(
  loaded: T | null | undefined,
  options?: UseDraftOptions,
) {
  const [saved, setSaved] = useState<T | null>(null);
  const [draft, setDraft] = useState<T | null>(null);
  const [epoch, setEpoch] = useState(0);

  const useVersion = options != null && Object.prototype.hasOwnProperty.call(options, 'version');
  const sourceKey = useVersion
    ? options.version
    : loaded == null
      ? null
      : JSON.stringify(loaded);
  const applied = useRef(false);
  const appliedKey = useRef<unknown>(undefined);

  useEffect(() => {
    if (!loaded) return;
    if (applied.current && Object.is(appliedKey.current, sourceKey)) return;
    applied.current = true;
    appliedKey.current = sourceKey;
    const d = clone(loaded);
    setSaved(d);
    setDraft(clone(d));
    setEpoch((n) => n + 1);
  }, [loaded, sourceKey]);

  const set = useCallback(<K extends keyof T>(key: K, patch: SectionPatch<T, K>) => {
    setDraft((current) => {
      if (!current) return current;
      const prev = current[key];
      const nextValue =
        prev !== null && typeof prev === 'object' && !Array.isArray(prev)
          && patch !== null && typeof patch === 'object' && !Array.isArray(patch)
          ? { ...(prev as object), ...(patch as object) }
          : patch;
      return { ...current, [key]: nextValue };
    });
  }, []);

  const changed = useMemo(() => {
    if (!saved || !draft) return [] as (keyof T)[];
    return (Object.keys(draft) as (keyof T)[]).filter((k) => !same(draft[k], saved[k]));
  }, [saved, draft]);

  const dirty = changed.length > 0;

  const discard = useCallback(() => {
    if (!saved) return;
    setDraft(clone(saved));
    setEpoch((n) => n + 1);
  }, [saved]);

  const commit = useCallback((next: T) => {
    const d = clone(next);
    setSaved(d);
    setDraft(clone(d));
    setEpoch((n) => n + 1);
  }, []);

  useUnsavedGuard({ when: dirty });

  return { saved, draft, set, setDraft, setSaved, changed, dirty, discard, commit, reset: epoch };
}

/** Read the active settings section from the query string (`section`, with `tab` as a fallback). */
export function sectionFromSearch(search: string, ids: string[], fallback?: string): string {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  const section = params.get('section') || '';
  if (ids.includes(section)) return section;
  const tab = params.get('tab') || '';
  if (ids.includes(tab)) return tab;
  return fallback && ids.includes(fallback) ? fallback : (ids[0] || '');
}

/** Write `section` into a query string, dropping a legacy `tab` parameter. */
export function searchWithSection(search: string, id: string): string {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  params.set('section', id);
  params.delete('tab');
  const s = params.toString();
  return s ? `?${s}` : '?';
}
