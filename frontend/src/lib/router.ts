// Hash routes, so the backend's static file server needs no rewrite rules.
import { useEffect, useState } from 'react';
import type { InboxTab } from '../types';

export type SettingsSection = 'connections' | 'users' | 'account' | 'history' | 'import' | 'tools';

export type LearningSection = 'summary' | 'notes';

export type Route =
  | { name: 'inbox'; tab: InboxTab }
  | { name: 'clients' }
  | { name: 'new-client' }
  | { name: 'client'; id: string; year?: number }
  | { name: 'settings'; section: SettingsSection }
  | { name: 'learning'; section: LearningSection };

const SECTIONS: SettingsSection[] = ['connections', 'users', 'account', 'history', 'import', 'tools'];
const TABS: InboxTab[] = ['todo', 'review', 'done'];

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent);
  const [first, second, third] = parts;
  if (first === 'clients' && second === 'new') return { name: 'new-client' };
  if (first === 'clients' && second) return { name: 'client', id: second, year: third ? Number(third) : undefined };
  if (first === 'clients') return { name: 'clients' };
  if (first === 'settings') {
    const section = SECTIONS.includes(second as SettingsSection) ? (second as SettingsSection) : 'connections';
    return { name: 'settings', section };
  }
  if (first === 'learning') return { name: 'learning', section: second === 'notes' ? 'notes' : 'summary' };
  const tab = TABS.includes(second as InboxTab) ? (second as InboxTab) : 'todo';
  return { name: 'inbox', tab };
}

export function hrefOf(route: Route): string {
  switch (route.name) {
    case 'inbox':
      return route.tab === 'todo' ? '#/inbox' : `#/inbox/${route.tab}`;
    case 'clients':
      return '#/clients';
    case 'new-client':
      return '#/clients/new';
    case 'client':
      return `#/clients/${encodeURIComponent(route.id)}` + (route.year ? `/${route.year}` : '');
    case 'settings':
      return `#/settings/${route.section}`;
    case 'learning':
      return route.section === 'notes' ? '#/learning/notes' : '#/learning';
  }
}

export function navigate(route: Route, replace = false): void {
  const href = hrefOf(route);
  if (replace) window.history.replaceState(null, '', href);
  else window.location.hash = href;
  if (replace) window.dispatchEvent(new HashChangeEvent('hashchange'));
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const update = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);
  return route;
}
