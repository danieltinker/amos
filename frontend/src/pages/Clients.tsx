import { useState } from 'react';
import { clients } from '../api';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { Icon } from '../components/Icon';
import { Notice } from '../components/Notice';
import { Status } from '../components/Status';
import { Tabs } from '../components/Tabs';
import { shortName, type Tone } from '../lib/copy';
import { CURRENT_TAX_YEAR, formatPhone, yearChoices } from '../lib/format';
import { useDebounced, useLoad } from '../lib/hooks';
import { hrefOf, navigate } from '../lib/router';
import type { ClientCaseSummary, ClientListItem } from '../types';

/** `חסרים 2 מסמכים` / `הכול התקבל` / `הכול נבדק ואושר`. Received is never shown as approved. */
export function caseSummary(summary: ClientCaseSummary | undefined): { tone: Tone; label: string } {
  if (!summary) return { tone: 'neutral', label: 'אין תיק לשנה הזו' };
  if (summary.closed) return { tone: 'neutral', label: 'התיק סגור' };
  if (summary.missing > 0) return { tone: 'missing', label: summary.missing === 1 ? 'חסר מסמך אחד' : `חסרים ${summary.missing} מסמכים` };
  if (summary.total > 0 && summary.approved >= summary.total) return { tone: 'approved', label: 'הכול נבדק ואושר' };
  if (summary.total === 0) return { tone: 'neutral', label: 'אין רשימת מסמכים' };
  return { tone: 'received', label: 'הכול התקבל · מחכה לבדיקה' };
}

export function Clients() {
  const [text, setText] = useState('');
  const [year, setYear] = useState(CURRENT_TAX_YEAR);
  const q = useDebounced(text.trim(), 250);
  const list = useLoad(() => clients.list({ q, limit: 200 }), [q]);
  const items = list.data?.items ?? [];

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>לקוחות</h1>
          <p className="muted">{list.data ? (list.data.total === 1 ? 'לקוח אחד במשרד' : `${list.data.total} לקוחות במשרד`) : ' '}</p>
        </div>
        <div className="page-header__actions">
          <Button icon="userPlus" large onClick={() => navigate({ name: 'new-client' })}>לקוח חדש</Button>
        </div>
      </header>

      <div className="toolbar">
        <label className="search">
          <Icon name="search" />
          <span className="visually-hidden">חיפוש לקוח</span>
          <input className="input" type="search" placeholder="חיפוש לפי שם, ת״ז, טלפון או מייל" value={text} onChange={e => setText(e.target.value)} />
        </label>
        <Tabs
          idPrefix="clients-year"
          label="שנת מס"
          variant="segmented"
          value={year}
          onChange={setYear}
          items={yearChoices().slice(0, 4).reverse().map(y => ({ id: y, label: String(y) }))}
        />
      </div>

      {list.error && <Notice kind="error">{list.error}</Notice>}
      {items.length > 0 && (
        <div className="card">
          <ul className="client-list" aria-label={`לקוחות, מצב המסמכים לשנת ${year}`}>
            {items.map(item => <ClientRow key={item.id} item={item} year={year} />)}
          </ul>
        </div>
      )}
      {list.data && !items.length && (
        <EmptyState
          icon="users"
          title={q ? 'לא מצאנו לקוח כזה' : 'עוד אין לקוחות'}
          action={<Button variant="secondary" icon="userPlus" onClick={() => navigate({ name: 'new-client' })}>לקוח חדש</Button>}
        >
          {q ? 'בדקו את האיות, או חפשו לפי ת״ז או טלפון.' : 'אפשר לפתוח לקוח אחד, או לייבא רשימה בהגדרות וכלים.'}
        </EmptyState>
      )}
      {!list.data && list.loading && <p className="muted loading-line">טוענים את רשימת הלקוחות…</p>}
    </div>
  );
}

function ClientRow({ item, year }: { item: ClientListItem; year: number }) {
  const summary = item.cases.find(c => c.year === year);
  const status = caseSummary(summary);
  const name = shortName(item.name);
  return (
    <li>
      <a className="client-row" href={hrefOf({ name: 'client', id: item.id, year: summary ? year : undefined })}>
        <span className="avatar" aria-hidden="true">{name.slice(0, 1)}</span>
        <span className="client-row__name">
          <b>{name}</b>
          <span className="muted small ltr">{item.identifier}</span>
        </span>
        <span className="client-row__work muted">{item.occupation || '—'}</span>
        <span className="client-row__phone muted ltr">{item.phone ? formatPhone(item.phone) : ''}</span>
        <span className="client-row__status">
          <Status tone={status.tone} label={status.label} />
          {summary && summary.total > 0 && (
            <span className="muted small">{summary.received} מתוך {summary.total} התקבלו</span>
          )}
        </span>
        <Icon name="chevron" size={18} />
      </a>
    </li>
  );
}
