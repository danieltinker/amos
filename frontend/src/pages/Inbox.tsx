import { useEffect, useState } from 'react';
import { documents, intake, operations } from '../api';
import { Button } from '../components/Button';
import { ChannelBadge } from '../components/ChannelBadge';
import { FileName } from '../components/FileName';
import { EmptyState } from '../components/EmptyState';
import { Icon } from '../components/Icon';
import { Notice } from '../components/Notice';
import { Tabs, tabPanelProps } from '../components/Tabs';
import { useToast } from '../components/Toast';
import { useApp } from '../lib/app';
import { actorName, CHANNEL_LABEL, channelOf, DOCUMENT_STATUS, NO_ID_FOUND_SHORT, shortName } from '../lib/copy';
import { describeItem, senderOf } from '../lib/describe';
import { formatFull, formatWhen } from '../lib/format';
import { messageOf, useDebounced, useLoad, usePolling } from '../lib/hooks';
import { hrefOf, navigate } from '../lib/router';
import type { Channel, Connection, InboxItem, InboxProblem, InboxTab } from '../types';
import { AddDocuments } from './AddDocuments';
import { DocumentPanel, type PanelFocus } from './DocumentPanel';
import { Status } from '../components/Status';

const TAB_LABELS: Record<InboxTab, string> = { todo: 'מחכים לך', review: 'לבדיקה ואישור', done: 'טופלו' };

const EMPTY_TEXT: Record<InboxTab, { title: string; body: string }> = {
  todo: { title: 'אין מסמכים שמחכים לך', body: 'כשיגיע מסמך שהמערכת לא בטוחה לגביו, הוא יופיע כאן.' },
  review: { title: 'אין מסמכים לבדיקה', body: 'מסמכים ששויכו לתיק מחכים כאן לבדיקה ולאישור סופי.' },
  done: { title: 'עוד לא טופלו מסמכים', body: 'מסמכים שאושרו או סומנו כלא רלוונטיים יופיעו כאן.' },
};

function greeting(name: string): string {
  const hour = Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: 'Asia/Jerusalem' }).format(new Date()));
  const part = hour < 12 ? 'בוקר טוב' : hour < 17 ? 'צהריים טובים' : 'ערב טוב';
  return `${part}, ${name}`;
}

function summaryLine(todo: number, review: number): string {
  if (!todo && !review) return 'הכול מטופל. מסמכים חדשים יופיעו כאן.';
  const parts: string[] = [];
  if (todo) parts.push(todo === 1 ? 'מסמך אחד מחכה לך' : `${todo} מסמכים מחכים לך`);
  if (review) parts.push(review === 1 ? 'מסמך אחד לבדיקה' : `${review} לבדיקה ואישור`);
  return parts.join(', ') + '.';
}

export function Inbox({ tab }: { tab: InboxTab }) {
  const { me, names } = useApp();
  const notify = useToast();
  const [text, setText] = useState('');
  const [channel, setChannel] = useState<Channel | ''>('');
  const [adding, setAdding] = useState<File[] | null>(null);
  const [open, setOpen] = useState<{ id: string; focus: PanelFocus } | null>(null);
  const [assigning, setAssigning] = useState('');
  const q = useDebounced(text.trim(), 250);
  const inbox = useLoad(() => intake.inbox({ tab, q, channel, limit: 50 }), [tab, q, channel]);
  const connections = useLoad(() => operations.connections(), []);
  usePolling(() => void inbox.reload(), 5000, !open && !adding);
  const dragging = useFileDrop(files => setAdding(files), !adding && !open);

  const counts = inbox.data?.counts;
  const name = shortName(me.display_name || actorName(me.actor_id, names));

  async function assignSuggested(item: InboxItem) {
    const suggestion = item.suggestion;
    if (!suggestion?.client || !suggestion.kind || !suggestion.year) return;
    setAssigning(item.id);
    try {
      await documents.assign(item.id, {
        version: item.version,
        client_id: suggestion.client.id,
        year: suggestion.year,
        kind: suggestion.kind,
        owner_identifier: suggestion.owner_identifier ?? undefined,
        requirement_id: suggestion.requirement_id ?? undefined,
        create_case: suggestion.action === 'open_case',
        create_requirement: true,
      });
      notify(`שויך לתיק של ${shortName(suggestion.client.name)} לשנת ${suggestion.year}. עכשיו הוא מחכה לבדיקה.`);
      await inbox.reload();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    } finally {
      setAssigning('');
    }
  }

  async function acknowledge(intakeId: string) {
    try {
      await intake.acknowledge(intakeId);
      await inbox.reload();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    }
  }

  async function restore(item: InboxItem) {
    setAssigning(item.id);
    try {
      await documents.restore(item.id, item.version);
      notify('המסמך חזר לטיפול, בלשונית "מחכים לך".');
      await inbox.reload();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    } finally {
      setAssigning('');
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>{greeting(name)}</h1>
          <p className="muted">{counts ? summaryLine(counts.todo, counts.review) : ' '}</p>
        </div>
        <div className="page-header__actions">
          <ConnectionChips connections={connections.data ?? []} />
          <Button icon="plus" large onClick={() => setAdding([])}>הוספת מסמכים</Button>
        </div>
      </header>

      <Tabs
        idPrefix="inbox"
        label="דואר נכנס"
        value={tab}
        onChange={next => navigate({ name: 'inbox', tab: next })}
        items={(['todo', 'review', 'done'] as InboxTab[]).map(id => ({ id, label: TAB_LABELS[id], count: counts?.[id] }))}
      />

      <div {...tabPanelProps('inbox', tab)} className="inbox-panel">
        <div className="toolbar">
          <label className="search">
            <Icon name="search" />
            <span className="visually-hidden">חיפוש</span>
            <input className="input" type="search" placeholder="חיפוש לפי לקוח, ת״ז או שם קובץ" value={text} onChange={e => setText(e.target.value)} />
          </label>
          <label className="toolbar__select">
            <span className="visually-hidden">איך הגיע</span>
            <select className="select" value={channel} onChange={e => setChannel(e.target.value as Channel | '')}>
              <option value="">כל הדרכים</option>
              {(Object.keys(CHANNEL_LABEL) as Channel[]).map(id => <option key={id} value={id}>{CHANNEL_LABEL[id]}</option>)}
            </select>
          </label>
        </div>

        {tab === 'todo' && <Problems problems={inbox.data?.problems ?? []} onAcknowledge={acknowledge} />}
        {inbox.error && <Notice kind="error">{inbox.error}</Notice>}

        {inbox.data && inbox.data.items.length > 0 && (
          <ul className="inbox-list" aria-label={TAB_LABELS[tab]}>
            {inbox.data.items.map(item => (
              <InboxRow
                key={item.id}
                item={item}
                names={names}
                busy={assigning === item.id}
                onOpen={focus => setOpen({ id: item.id, focus })}
                onAssign={() => assignSuggested(item)}
                onRestore={() => restore(item)}
              />
            ))}
          </ul>
        )}
        {inbox.data && !inbox.data.items.length && (
          <EmptyState
            icon={tab === 'done' ? 'checkCircle' : 'inbox'}
            title={q || channel ? 'לא מצאנו מסמכים שמתאימים לחיפוש' : EMPTY_TEXT[tab].title}
            action={tab === 'todo' && !q && !channel ? <Button variant="secondary" icon="plus" onClick={() => setAdding([])}>הוספת מסמכים</Button> : undefined}
          >
            {q || channel ? 'נסו מילה אחרת, או בחרו "כל הדרכים".' : EMPTY_TEXT[tab].body}
          </EmptyState>
        )}
        {!inbox.data && inbox.loading && <p className="muted loading-line">טוענים את הדואר הנכנס…</p>}
      </div>

      {dragging && (
        <div className="drop-hint" aria-hidden="true">
          <Icon name="upload" size={40} />
          <b>אפשר לשחרר כאן את הקבצים</b>
        </div>
      )}
      {adding && <AddDocuments initialFiles={adding} onClose={() => { setAdding(null); void inbox.reload(); }} />}
      {open && (
        <DocumentPanel
          id={open.id}
          focus={open.focus}
          onClose={() => setOpen(null)}
          onChanged={() => void inbox.reload()}
        />
      )}
    </div>
  );
}

function InboxRow({ item, names, busy, onOpen, onAssign, onRestore }: {
  item: InboxItem;
  names: Record<string, string>;
  busy: boolean;
  onOpen: (focus: PanelFocus) => void;
  onAssign: () => void;
  onRestore: () => void;
}) {
  const description = describeItem(item, names);
  const status = DOCUMENT_STATUS[item.status];
  const primary = description.primary;
  const titleId = 'row-' + item.id;
  return (
    <li className={'inbox-row inbox-row--' + status.tone} aria-labelledby={titleId}>
      <ChannelBadge channel={channelOf(item.channel, item.source)} />
      <div className="inbox-row__main">
        <button type="button" className="inbox-row__title" id={titleId} onClick={() => onOpen(primary.kind === 'open' ? primary.focus ?? 'auto' : 'auto')}>
          {description.what}
        </button>
        {description.whose && <span className="inbox-row__whose">{description.whose}</span>}
        <span className="inbox-row__file"><FileName>{item.filename}</FileName></span>
        <span className="inbox-row__meta muted">
          <time dateTime={new Date(item.created_at * 1000).toISOString()} title={formatFull(item.created_at)}>{formatWhen(item.created_at)}</time> · <bdi>{senderOf(item)}</bdi>
        </span>
      </div>
      <div className="inbox-row__say">
        <Status tone={status.tone} label={status.label} />
        {description.warning && <p className="identity-warning"><Icon name="alert" size={18} />{description.warning}</p>}
        {!description.warning && item.identity_note === 'no_id_found' && (
          <p className="identity-warning"><Icon name="alert" size={18} />{NO_ID_FOUND_SHORT}</p>
        )}
        <p>{description.sentence}</p>
      </div>
      <div className="inbox-row__actions">
        {primary.kind === 'assign' && <Button onClick={onAssign} busy={busy}>{primary.label}</Button>}
        {primary.kind === 'restore' && <Button variant="secondary" icon="refresh" onClick={onRestore} busy={busy}>{primary.label}</Button>}
        {primary.kind === 'open' && (
          <Button variant={item.status === 'approved' || item.status === 'dismissed' || item.status === 'superseded' ? 'quiet' : 'secondary'} onClick={() => onOpen(primary.focus ?? 'auto')}>
            {primary.label}
          </Button>
        )}
        {description.secondary && <Button variant="quiet" onClick={() => onOpen('client')}>זה לא נכון</Button>}
      </div>
    </li>
  );
}

function Problems({ problems, onAcknowledge }: { problems: InboxProblem[]; onAcknowledge: (id: string) => void }) {
  if (!problems.length) return null;
  return (
    <section className="problems" aria-labelledby="problems-title">
      <h2 id="problems-title" className="problems__title">
        <Icon name="alert" size={18} />
        {problems.length === 1 ? 'משהו אחד לא הגיע כמו שצריך' : `${problems.length} דברים לא הגיעו כמו שצריך`}
      </h2>
      <ul>
        {problems.map(problem => (
          <li key={problem.id}>
            <span className="grow">
              <b>{problem.reason_text || problem.detail || 'משהו לא נקלט.'}</b>
              <span className="muted small problems__meta">
                {problem.channel ? CHANNEL_LABEL[problem.channel] : ''}{problem.sender_label ? <> · <bdi>{problem.sender_label}</bdi></> : ''} · {formatWhen(problem.created_at)}
              </span>
            </span>
            <Button variant="secondary" onClick={() => onAcknowledge(problem.id)}>טופל</Button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const CHIP_TEXT: Record<Connection['state'], string> = {
  connected: 'מחובר',
  manual_only: 'העלאה ידנית',
  error: 'יש תקלה',
  simulator: 'מצב בדיקה',
  off: 'כבוי',
};

const CHIP_CLASS: Record<Connection['state'], string> = {
  connected: 'chip--connected',
  manual_only: 'chip--manual',
  error: 'chip--error',
  simulator: 'chip--manual',
  off: 'chip--manual',
};

function ConnectionChips({ connections }: { connections: Connection[] }) {
  const shown = connections.filter(item => item.id === 'email' || item.id === 'whatsapp');
  if (!shown.length) return null;
  return (
    <div className="chips" aria-label="חיבורים">
      {shown.map(item => (
        <a key={item.id} className={'chip ' + CHIP_CLASS[item.state]} href={hrefOf({ name: 'settings', section: 'connections' })}>
          <span className="chip__dot" aria-hidden="true" />
          {item.id === 'email' ? 'מייל' : 'וואטסאפ'}: {CHIP_TEXT[item.state]}
        </a>
      ))}
    </div>
  );
}

/** Files dragged anywhere onto the page open the add-documents dialog. */
function useFileDrop(onDrop: (files: File[]) => void, enabled: boolean): boolean {
  const [dragging, setDragging] = useState(false);
  const dropRef = useLatest(onDrop);
  useEffect(() => {
    if (!enabled) return;
    let depth = 0;
    const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files');
    function enter(event: DragEvent) {
      if (!hasFiles(event)) return;
      depth += 1;
      setDragging(true);
    }
    function leave() {
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    }
    function over(event: DragEvent) {
      if (hasFiles(event)) event.preventDefault();
    }
    function drop(event: DragEvent) {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      setDragging(false);
      dropRef.current(Array.from(event.dataTransfer?.files ?? []));
    }
    window.addEventListener('dragenter', enter);
    window.addEventListener('dragleave', leave);
    window.addEventListener('dragover', over);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', enter);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('dragover', over);
      window.removeEventListener('drop', drop);
    };
  }, [enabled, dropRef]);
  return dragging;
}

function useLatest<T>(value: T) {
  const [ref] = useState(() => ({ current: value }));
  ref.current = value;
  return ref;
}
