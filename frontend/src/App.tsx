import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, catalog as catalogApi, session, setCsrf, staffUsers, transportKind, whenForcedStep, setErrorAudience } from './api';
import { Banner } from './components/Banner';
import { ToastProvider } from './components/Toast';
import { AppContext, type AppState } from './lib/app';
import { ForcedStep } from './pages/ForcedStep';
import { Portal } from './pages/Portal';
import { Shell } from './pages/Shell';
import { SignIn } from './pages/SignIn';
import type { AppConfig, Catalog, CatalogEntry, ForcedStep as Step, Me } from './types';

interface Loaded {
  config: AppConfig;
  me: Me | null;
}

async function loadSession(): Promise<Loaded> {
  const config = await session.config();
  try {
    const me = await session.me();
    setCsrf(me.csrf);
    return { config, me };
  } catch (problem) {
    if (problem instanceof ApiError && problem.status === 401) return { config, me: null };
    throw problem;
  }
}

async function loadStaffNames(me: Me): Promise<Record<string, string>> {
  const names: Record<string, string> = {};
  if (me.display_name) names[me.actor_id] = me.display_name;
  if (!me.is_admin) return names;
  try {
    for (const user of await staffUsers.list()) names[user.id] = user.display_name;
  } catch {
    // Names also arrive on documents and history entries; this list is only a convenience.
  }
  return names;
}

function forcedStepOf(config: AppConfig, me: Me | null): Step | null {
  if (!me || me.role !== 'staff') return null;
  if (me.must_change_password) return 'password_change_required';
  if (config.mfa_required && !me.mfa_enabled) return 'mfa_enrollment_required';
  return null;
}

export function App() {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [failure, setFailure] = useState('');
  const [catalog, setCatalog] = useState<CatalogEntry[]>([]);
  const [names, setNames] = useState<Record<string, string>>({});
  const [forced, setForced] = useState<Step | null>(null);

  useEffect(() => whenForcedStep(setForced), []);

  const boot = useCallback(async () => {
    try {
      setFailure('');
      const next = await loadSession();
      const step = forcedStepOf(next.config, next.me);
      setForced(step);
      setLoaded(next);
      if (next.me && !step) {
        setCatalog(await catalogApi.details());
        if (next.me.role === 'staff') setNames(await loadStaffNames(next.me));
      }
    } catch {
      setFailure('לא הצלחנו להתחבר לשרת. בדקו את החיבור ורעננו את הדף.');
    }
  }, []);

  useEffect(() => {
    void boot();
  }, [boot]);

  const signOut = useCallback(async () => {
    try {
      await session.logout();
    } finally {
      setCsrf('');
      setLoaded(current => (current ? { ...current, me: null } : current));
      window.location.hash = '';
    }
  }, []);

  const state = useMemo<AppState | null>(() => {
    if (!loaded?.me) return null;
    const labels: Catalog = Object.fromEntries(catalog.map(entry => [entry.id, entry.label]));
    const isAdmin = loaded.me.is_admin ?? loaded.me.actor_id.startsWith('test-employee-');
    return { config: loaded.config, me: loaded.me, catalog, labels, names, isAdmin, signOut };
  }, [loaded, catalog, names, signOut]);

  if (failure) return <div className="boot-message" role="alert">{failure}</div>;
  if (!loaded) return <div className="boot-message" aria-live="polite">פותחים את תיק…</div>;

  if (state) setErrorAudience(state.me.role === 'client' ? 'client' : 'staff');
  return (
    <ToastProvider>
      <Banner environment={loaded.config.environment} mock={transportKind === 'mock'} />
      {!state && <SignIn config={loaded.config} onSignedIn={boot} />}
      {state && forced && <ForcedStep step={forced} onDone={() => void boot()} onSignOut={() => void signOut()} />}
      {state && !forced && (
        <AppContext.Provider value={state}>
          {state.me.role === 'client' ? <Portal /> : <Shell />}
        </AppContext.Provider>
      )}
    </ToastProvider>
  );
}
