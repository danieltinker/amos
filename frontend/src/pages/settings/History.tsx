import { cases, documents, operations } from '../../api';
import { EmptyState } from '../../components/EmptyState';
import { Notice } from '../../components/Notice';
import { useApp } from '../../lib/app';
import { formatFull, formatWhen } from '../../lib/format';
import { buildHistoryIndex, historySentence } from '../../lib/history';
import { useLoad } from '../../lib/hooks';
import type { AuditEntry } from '../../types';

async function loadHistory() {
  const [entries, allCases, allDocs] = await Promise.all([operations.history(), cases.list(), documents.listAll()]);
  return { entries, allCases, allDocs };
}

function dayOf(entry: AuditEntry): string {
  return formatWhen(entry.time).replace(/ \d\d:\d\d$/, '');
}

export function History() {
  const { names, labels } = useApp();
  const loaded = useLoad(loadHistory, []);
  if (loaded.error) return <Notice kind="error">{loaded.error}</Notice>;
  if (!loaded.data) return <p className="muted">טוענים…</p>;
  const index = buildHistoryIndex(loaded.data.allCases, loaded.data.allDocs, labels);
  const groups = new Map<string, AuditEntry[]>();
  for (const entry of loaded.data.entries) groups.set(dayOf(entry), [...(groups.get(dayOf(entry)) ?? []), entry]);

  return (
    <div className="stack">
      <div>
        <h2 className="section-title">היסטוריית פעולות</h2>
        <p className="muted">מה קרה במערכת, מהחדש לישן. מוצגות 100 הפעולות האחרונות.</p>
      </div>
      {!loaded.data.entries.length && <EmptyState icon="history" title="עוד אין פעולות" />}
      {[...groups.entries()].map(([day, entries]) => (
        <section key={day} className="card history-day" aria-label={day}>
          <h3 className="history-day__title">{day}</h3>
          <ol className="history-list">
            {entries.map(entry => (
              <li key={entry.id}>
                <time className="muted small" dateTime={new Date(entry.time * 1000).toISOString()} title={formatFull(entry.time)}>
                  {new Date(entry.time * 1000).toTimeString().slice(0, 5)}
                </time>
                <span>{historySentence(entry, index, names, labels)}</span>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}
