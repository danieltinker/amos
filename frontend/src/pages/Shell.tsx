import { useEffect, useState } from 'react';
import { intake } from '../api';
import { Brand } from '../components/Brand';
import { Icon, type IconName } from '../components/Icon';
import { useApp } from '../lib/app';
import { actorName, shortName } from '../lib/copy';
import { usePolling } from '../lib/hooks';
import { hrefOf, useRoute, type Route } from '../lib/router';
import { ClientPage } from './ClientPage';
import { Clients } from './Clients';
import { Inbox } from './Inbox';
import { NewClient } from './NewClient';
import { Settings } from './Settings';

interface NavEntry {
  id: 'inbox' | 'clients' | 'settings';
  label: string;
  icon: IconName;
  route: Route;
}

const NAV: NavEntry[] = [
  { id: 'inbox', label: 'דואר נכנס', icon: 'inbox', route: { name: 'inbox', tab: 'todo' } },
  { id: 'clients', label: 'לקוחות', icon: 'users', route: { name: 'clients' } },
  { id: 'settings', label: 'הגדרות וכלים', icon: 'settings', route: { name: 'settings', section: 'connections' } },
];

function sectionOf(route: Route): NavEntry['id'] {
  if (route.name === 'inbox') return 'inbox';
  if (route.name === 'settings') return 'settings';
  return 'clients';
}

const PAGE_TITLES: Record<NavEntry['id'], string> = { inbox: 'דואר נכנס', clients: 'לקוחות', settings: 'הגדרות וכלים' };

/** The waiting count next to "דואר נכנס", refreshed in the background. */
function useTodoCount(): number | null {
  const [count, setCount] = useState<number | null>(null);
  async function refresh() {
    try {
      const result = await intake.inbox({ tab: 'todo', limit: 1 });
      setCount(result.counts.todo);
    } catch {
      setCount(null);
    }
  }
  useEffect(() => { void refresh(); }, []);
  usePolling(refresh, 15000);
  return count;
}

export function Shell() {
  const { me, names, signOut } = useApp();
  const route = useRoute();
  const current = sectionOf(route);
  const todo = useTodoCount();
  const name = shortName(me.display_name || actorName(me.actor_id, names));

  useEffect(() => {
    document.title = `${PAGE_TITLES[current]} · תיק`;
  }, [current]);

  return (
    <div className="shell">
      <a className="skip-link" href="#main">דילוג לתוכן</a>
      <aside className="sidebar">
        <Brand subtitle="המשרד" />
        <nav aria-label="ניווט ראשי">
          <ul className="nav">
            {NAV.map(entry => (
              <li key={entry.id}>
                <a className="nav__link" href={hrefOf(entry.route)} aria-current={current === entry.id ? 'page' : undefined}>
                  <Icon name={entry.icon} size={22} />
                  <span className="grow">{entry.label}</span>
                  {entry.id === 'inbox' && todo !== null && todo > 0 && (
                    <span className="nav__count" aria-label={`${todo} מחכים לך`}>{todo}</span>
                  )}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="sidebar__user">
          <span className="avatar" aria-hidden="true">{name.slice(0, 1)}</span>
          <span className="grow">
            <b>{name}</b>
            <span className="sidebar__links">
              <a className="small" href={hrefOf({ name: 'settings', section: 'account' })}>החשבון שלי</a>
              <button type="button" className="sidebar__logout small" onClick={() => void signOut()}>
                <Icon name="logout" size={16} />יציאה
              </button>
            </span>
          </span>
        </div>
      </aside>
      <main id="main" className="main" tabIndex={-1}>
        {route.name === 'inbox' && <Inbox tab={route.tab} />}
        {route.name === 'clients' && <Clients />}
        {route.name === 'new-client' && <NewClient />}
        {route.name === 'client' && <ClientPage id={route.id} year={route.year} />}
        {route.name === 'settings' && <Settings section={route.section} />}
      </main>
    </div>
  );
}
