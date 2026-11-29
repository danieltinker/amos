import { useState } from 'react';
import { operations } from '../../api';
import { Button } from '../../components/Button';
import { EmptyState } from '../../components/EmptyState';
import { Notice } from '../../components/Notice';
import { formatFull, formatWhen } from '../../lib/format';
import { historySentence } from '../../lib/history';
import { messageOf, useLoad } from '../../lib/hooks';
import type { HistoryEntry } from '../../types';

const PAGE = 50;

function dayOf(entry: HistoryEntry): string {
  return formatWhen(entry.time).replace(/ \d\d:\d\d$/, '');
}

function clock(seconds: number): string {
  return new Date(seconds * 1000).toTimeString().slice(0, 5);
}

function groupByDay(entries: HistoryEntry[]): [string, HistoryEntry[]][] {
  const groups = new Map<string, HistoryEntry[]>();
  for (const entry of entries) groups.set(dayOf(entry), [...(groups.get(dayOf(entry)) ?? []), entry]);
  return [...groups.entries()];
}

export function History() {
  const first = useLoad(() => operations.history({ limit: PAGE }), []);
  const [more, setMore] = useState<HistoryEntry[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState('');

  if (first.error) return <Notice kind="error">{first.error}</Notice>;
  if (!first.data) return <p className="muted">טוענים…</p>;
  const entries = [...first.data.items, ...more];
  const total = first.data.total;

  async function loadMore() {
    setLoadingMore(true);
    setMoreError('');
    try {
      const page = await operations.history({ limit: PAGE, offset: entries.length });
      setMore(list => [...list, ...page.items]);
    } catch (problem) {
      setMoreError(messageOf(problem));
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <div className="stack">
      <div>
        <h2 className="section-title">היסטוריית פעולות</h2>
        <p className="muted">מה קרה במערכת, מהחדש לישן.</p>
      </div>
      {!entries.length && <EmptyState icon="history" title="עוד אין פעולות" />}
      {groupByDay(entries).map(([day, items]) => (
        <section key={day} className="card history-day" aria-label={day}>
          <h3 className="history-day__title">{day}</h3>
          <ol className="history-list">
            {items.map(entry => (
              <li key={entry.id}>
                <time className="muted small" dateTime={new Date(entry.time * 1000).toISOString()} title={formatFull(entry.time)}>{clock(entry.time)}</time>
                <span>{historySentence(entry)}</span>
              </li>
            ))}
          </ol>
        </section>
      ))}
      {moreError && <Notice kind="error">{moreError}</Notice>}
      {entries.length < total && (
        <div><Button variant="secondary" onClick={loadMore} busy={loadingMore}>פעולות קודמות</Button></div>
      )}
    </div>
  );
}
