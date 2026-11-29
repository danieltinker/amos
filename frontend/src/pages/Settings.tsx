import { Icon, type IconName } from '../components/Icon';
import { useApp } from '../lib/app';
import { hrefOf, type SettingsSection } from '../lib/router';
import { Account } from './settings/Account';
import { Connections } from './settings/Connections';
import { History } from './settings/History';
import { ImportClients } from './settings/ImportClients';
import { TestTools } from './settings/TestTools';
import { Users } from './settings/Users';

interface SectionEntry {
  id: SettingsSection;
  label: string;
  icon: IconName;
  visible: boolean;
}

export function Settings({ section }: { section: SettingsSection }) {
  const { config, isAdmin } = useApp();
  const entries: SectionEntry[] = [
    { id: 'connections', label: 'חיבורים', icon: 'link', visible: true },
    { id: 'history', label: 'היסטוריית פעולות', icon: 'history', visible: true },
    { id: 'import', label: 'ייבוא רשימת לקוחות', icon: 'list', visible: true },
    { id: 'users', label: 'משתמשי המשרד', icon: 'users', visible: isAdmin },
    { id: 'account', label: 'החשבון שלי', icon: 'key', visible: true },
    { id: 'tools', label: 'כלי בדיקה', icon: 'test', visible: config.environment === 'test' },
  ];
  const shown = entries.filter(entry => entry.visible);
  const active = shown.find(entry => entry.id === section) ?? shown[0];

  return (
    <div className="page">
      <header className="page-header">
        <h1>הגדרות וכלים</h1>
      </header>
      <div className="settings">
        <nav aria-label="הגדרות">
          <ul className="subnav">
            {shown.map(entry => (
              <li key={entry.id}>
                <a href={hrefOf({ name: 'settings', section: entry.id })} aria-current={entry.id === active.id ? 'page' : undefined}>
                  <Icon name={entry.icon} />
                  {entry.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <section className="settings__content" aria-label={active.label}>
          {active.id === 'connections' && <Connections />}
          {active.id === 'history' && <History />}
          {active.id === 'import' && <ImportClients />}
          {active.id === 'users' && <Users />}
          {active.id === 'account' && <Account />}
          {active.id === 'tools' && <TestTools />}
        </section>
      </div>
    </div>
  );
}
