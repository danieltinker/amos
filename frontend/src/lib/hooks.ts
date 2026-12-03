import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, troubleSentence } from '../api';

export interface Loaded<T> {
  data: T | null;
  error: string;
  /** HTTP status of the last failure, 0 when there was none or no response. */
  errorStatus: number;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Load data once per `deps` change and expose a `reload`. Stale responses are ignored. */
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[]): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [errorStatus, setErrorStatus] = useState(0);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const reload = useCallback(async () => {
    generation.current += 1;
    const mine = generation.current;
    try {
      const value = await loaderRef.current();
      if (mine !== generation.current) return;
      setData(value);
      setError('');
      setErrorStatus(0);
    } catch (problem) {
      if (mine !== generation.current) return;
      setError(messageOf(problem));
      setErrorStatus(problem instanceof ApiError ? problem.status : 0);
    } finally {
      if (mine === generation.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, errorStatus, loading, reload };
}

/** Call `tick` every `ms` while the tab is visible. */
export function usePolling(tick: () => void, ms: number, enabled = true) {
  const tickRef = useRef(tick);
  tickRef.current = tick;
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') tickRef.current();
    }, ms);
    return () => window.clearInterval(timer);
  }, [ms, enabled]);
}

export function useDebounced<T>(value: T, ms: number): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setCurrent(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return current;
}

export function messageOf(problem: unknown): string {
  if (problem instanceof ApiError) return problem.message || troubleSentence();
  return troubleSentence();
}

/** Run an action with a busy flag and a readable error. Returns the result or null on failure. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = useCallback(async <R,>(work: () => Promise<R>): Promise<R | null> => {
    setBusy(true);
    setError('');
    try {
      return await work();
    } catch (problem) {
      setError(messageOf(problem));
      return null;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}
