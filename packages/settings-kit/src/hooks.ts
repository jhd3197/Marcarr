import { useCallback, useEffect, useMemo, useState } from 'react';

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

type SectionPatch<T, K extends keyof T> = T[K] extends Record<string, unknown>
  ? Partial<T[K]>
  : T[K];

/**
 * One in-memory draft of a settings document, keyed by section.
 * `set(section, patch)` merges an object patch into that section (same
 * pattern Marcarr's settings page uses). `reset` bumps when the draft is
 * replaced so uncontrolled secret fields can close their editors.
 */
export function useDraft<T extends Record<string, unknown>>(loaded: T | null | undefined) {
  const [saved, setSaved] = useState<T | null>(null);
  const [draft, setDraft] = useState<T | null>(null);
  const [epoch, setEpoch] = useState(0);

  useEffect(() => {
    if (!loaded) return;
    const d = clone(loaded);
    setSaved(d);
    setDraft(clone(d));
    setEpoch((n) => n + 1);
  }, [loaded]);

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

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  return { saved, draft, set, setDraft, changed, dirty, discard, commit, reset: epoch };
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
