// "בקרה ולמידה" (spec §7): how the wet test is going, in plain words, for the office's admins.
// A few numbers, short ranked lists with one sentence each about what they mean, documents to
// open, a CSV, and the staff's own problem reports.
import { useState, type ReactNode } from 'react';
import { analytics, notes as notesApi, type CodeCount, type FallbackKind, type DrillFilter, type DrillRow, type Period, type StaffNote, type Summary } from '../apiV03';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { Icon, type IconName } from '../components/Icon';
import { Notice } from '../components/Notice';
import { Status } from '../components/Status';
import { Tabs, tabPanelProps } from '../components/Tabs';
import { useToast } from '../components/Toast';
import { kindLabel, useApp } from '../lib/app';
import {
  channelText,
  correctionText,
  decisionText,
  errorText,
  FAILED_CODES,
  FILED_CODES,
  judgeCheckText,
  readerText,
  verdictText,
} from '../lib/codes';
import { actorName, shortName } from '../lib/copy';
import { formatFull, formatWhen } from '../lib/format';
import { messageOf, useAction, useLoad, type Loaded } from '../lib/hooks';
import { hrefOf, type LearningSection } from '../lib/router';
import { DocumentPanel } from './DocumentPanel';

// ---------- small helpers ----------

type PeriodChoice = '7' | '30' | 'all';

const PERIODS: { id: PeriodChoice; label: string }[] = [
  { id: '7', label: '7 ימים אחרונים' },
  { id: '30', label: '30 יום אחרונים' },
  { id: 'all', label: 'מההתחלה' },
];

function periodOf(choice: PeriodChoice): Period {
  if (choice === 'all') return {};
  return { from: Math.floor(Date.now() / 1000) - Number(choice) * 86400 };
}

function percent(part: number, whole: number): string {
  if (!whole) return '';
  return `${Math.round((part / whole) * 100)}%`;
}

function seconds(ms: number | null): string {
  if (ms === null) return '—';
  if (ms < 1000) return 'פחות משנייה';
  const value = ms / 1000;
  return value < 10 ? `${value.toFixed(1)} שניות` : `${Math.round(value)} שניות`;
}

function n(value: number): string {
  return value.toLocaleString('he-IL');
}

/** Codes with the same Hebrew sentence (unknown codes, synonyms) become one line. */
function merge(items: { text: string; count: number }[]): { text: string; count: number }[] {
  const merged = new Map<string, number>();
  for (const item of items) merged.set(item.text, (merged.get(item.text) ?? 0) + item.count);
  return [...merged.entries()].map(([text, count]) => ({ text, count })).sort((a, b) => b.count - a.count);
}

function translated(counts: CodeCount[], text: (code: string) => string) {
  return merge(counts.map(item => ({ text: text(item.code), count: item.count })));
}

// ---------- the page ----------

export function Learning({ section }: { section: LearningSection }) {
  const { isAdmin } = useApp();
  const openNotes = useLoad(() => (isAdmin ? notesApi.list() : Promise.resolve([] as StaffNote[])), [isAdmin]);
  const openCount = openNotes.data?.filter(note => note.status === 'open').length;

  if (!isAdmin) {
    return (
      <div className="page">
        <header className="page-header"><h1>בקרה ולמידה</h1></header>
        <Notice kind="info">העמוד הזה פתוח רק למנהלי המערכת במשרד.</Notice>
      </div>
    );
  }

  return (
    <div className="page learning">
      <header className="page-header">
        <div>
          <h1>בקרה ולמידה</h1>
          <p className="muted">מה קרה למסמכים שנכנסו, איפה המערכת טעתה ומה הצוות תיקן. מכאן לומדים מה לשפר.</p>
        </div>
      </header>
      <nav aria-label="בקרה ולמידה">
        <ul className="subnav subnav--row">
          <li>
            <a href={hrefOf({ name: 'learning', section: 'summary' })} aria-current={section === 'summary' ? 'page' : undefined}>
              <Icon name="chart" />סיכום
            </a>
          </li>
          <li>
            <a href={hrefOf({ name: 'learning', section: 'notes' })} aria-current={section === 'notes' ? 'page' : undefined}>
              <Icon name="flag" />דיווחים מהצוות
              {openCount ? <span className="nav__count" aria-label={`${openCount} פתוחים`}>{openCount}</span> : null}
            </a>
          </li>
        </ul>
      </nav>
      {section === 'summary' && <SummarySection />}
      {section === 'notes' && <NotesSection loaded={openNotes} />}
    </div>
  );
}

// ---------- summary ----------

function SummarySection() {
  const [choice, setChoice] = useState<PeriodChoice>('30');
  const summary = useLoad(() => analytics.summary(periodOf(choice)), [choice]);
  const data = summary.data;

  return (
    <div className="stack learning__body">
      <div className="toolbar learning__toolbar">
        <Tabs
          variant="segmented"
          label="תקופה"
          idPrefix="period"
          items={PERIODS}
          value={choice}
          onChange={setChoice}
        />
        <span className="grow" />
        <CsvDownload />
      </div>
      <div {...tabPanelProps('period', choice)} className="stack">
        {summary.error && (
          <Notice kind="error" action={<Button variant="secondary" onClick={() => void summary.reload()}>לנסות שוב</Button>}>
            {summary.errorStatus === 404 ? 'הנתונים עוד לא זמינים בשרת הזה.' : summary.error}
          </Notice>
        )}
        {summary.loading && !data && <SummarySkeleton />}
        {data && data.documents === 0 && (
          <EmptyState icon="chart" title="עוד אין נתונים לתקופה הזו">
            כשמסמכים ייכנסו למערכת, יופיע כאן מה קרה להם. אפשר לבחור תקופה ארוכה יותר למעלה.
          </EmptyState>
        )}
        {data && data.documents > 0 && <SummaryView data={data} loading={summary.loading} />}
      </div>
    </div>
  );
}

function SummarySkeleton() {
  return (
    <div className="stack" aria-busy="true">
      <p className="muted loading-line" role="status">מחשבים את הנתונים…</p>
      <div className="kpis">
        {[0, 1, 2, 3].map(i => <div key={i} className="kpi kpi--skeleton" aria-hidden="true" />)}
      </div>
    </div>
  );
}

function SummaryView({ data, loading }: { data: Summary; loading: boolean }) {
  const { labels } = useApp();
  // Failed documents have their own list below; "waited" is only what a person had to decide.
  const waited = translated(data.byDecision.filter(item => !FILED_CODES.has(item.code) && !FAILED_CODES.has(item.code)), decisionText);
  const failed = merge(data.byError.map(item => ({ text: errorText(item.stage, item.type), count: item.count })));
  const corrected = translated(data.corrections.byCategory.filter(item => item.code !== 'none'), correctionText);
  const checks = translated(data.judge.byCheck, judgeCheckText);
  const outcomes = translated(data.reader.byOutcome, readerText);
  const asked = data.reader.calls + data.reader.avoided;

  return (
    <div className="stack" aria-busy={loading || undefined}>
      <div className="kpis">
        <Kpi icon="inbox" value={data.documents} label="מסמכים נכנסו" sub="כל מה שהגיע בתקופה, מכל הדרכים." />
        <Kpi icon="checkCircle" tone="approved" value={data.autoFiled} label="שויכו לבד" sub={`${percent(data.autoFiled, data.documents)} מהמסמכים, בלי שמישהו נגע.`} />
        <Kpi icon="clock" tone="attention" value={data.held} label="חיכו לאדם" sub={`${percent(data.held, data.documents)} מהמסמכים חיכו שמישהו במשרד יחליט.`} />
        <Kpi icon="alert" tone="missing" value={data.failed} label="נכשלו" sub="העיבוד נכשל. הקובץ נשמר ואפשר לשייך ידנית." />
      </div>
      {data.notMeasured > 0 && (
        <p className="muted small">
          {n(data.notMeasured)} מהמסמכים עוד לא עברו עיבוד מאז שהמדידה הופעלה (נכנסו לפני העדכון, או שהם עדיין בתור), ולכן הם לא נספרים במספרים האחרים.
        </p>
      )}
      {(data.timings.p50Ms !== null || data.timings.p95Ms !== null) && (
        <p className="muted small">
          זמן טיפול במסמך: בדרך כלל {seconds(data.timings.p50Ms)}; המסמכים האיטיים לקחו עד {seconds(data.timings.p95Ms)}.
        </p>
      )}

      <div className="learning__grid">
        <RankCard
          icon="clock"
          title="למה מסמכים חיכו לבדיקה"
          items={waited}
          whole={data.held}
          empty="אף מסמך לא חיכה. הכול שויך לבד."
          meaning="הסיבות שבגללן מסמך לא שויך לבד. סיבה שחוזרת הרבה היא המקום הראשון לשפר."
        />
        <RankCard
          icon="alert"
          title="מה נכשל"
          items={failed}
          whole={data.failed}
          tone="missing"
          empty="שום עיבוד לא נכשל."
          meaning="בכל המקרים האלה הקובץ המקורי נשמר. מספר גבוה בשלב אחד הוא תקלה שכדאי לספר עליה למפתח."
        />
        <RankCard
          icon="edit"
          title="מה הצוות תיקן"
          items={corrected}
          whole={data.corrections.total}
          tone="attention"
          empty="הצוות עוד לא תיקן שום הצעה."
          meaning="כל פעם שמישהו במשרד שינה את מה שהמערכת הציעה. כאן המערכת טעתה, וזה המידע החשוב ביותר ללמידה."
        >
          {data.corrections.byKind.length > 0 && (
            <div className="rank-sub">
              <h4>באיזה סוג טופס</h4>
              <ul className="rank">
                {data.corrections.byKind.slice(0, 6).map(item => (
                  <RankLine
                    key={item.kind}
                    text={kindLabel(labels, item.kind)}
                    count={item.wrong}
                    max={item.total}
                    tone="attention"
                    value={`${n(item.wrong)} מתוך ${n(item.total)}`}
                  />
                ))}
              </ul>
            </div>
          )}
        </RankCard>
        <RankCard
          icon="shield"
          title="הבדיקה לפני שיוך"
          items={checks}
          whole={data.judge.pass + data.judge.hold}
          empty={data.judge.pass + data.judge.hold ? 'כל הבדיקות עברו בכל המסמכים.' : 'עוד לא נבדקו מסמכים.'}
          meaning="כל מסמך נבדק שוב לפני שיוך. בדיקה שלא עברה עוצרת רק מסמך שעמד להשתייך לבד; מסמך שחיכה לאדם מסיבה אחרת נספר כאן, אבל לא נעצר בגללה."
          lead={data.judge.pass + data.judge.hold > 0 ? (
            <p className="rank-lead">
              <b>{n(data.judge.hold)}</b> מסמכים נעצרו בגלל הבדיקה · <b>{n(data.judge.pass)}</b> לא נעצרו בגללה
            </p>
          ) : undefined}
        />
        <RankCard
          icon="question"
          title="כמה פעמים שאלנו את Claude"
          items={outcomes}
          whole={data.reader.calls}
          empty={data.reader.calls ? 'אין פירוט לתשובות.' : 'Claude לא נשאל בתקופה הזו.'}
          meaning="בבדיקה הנוכחית (מצב verify) Claude בודק כל מסמך שמותר לשלוח, גם כשהקריאה בשרת הספיקה. הטבלה לפי סוג טופס מראה מתי כבר אפשר לוותר על הבדיקה הזו: הרבה פעמים ש־Claude רק אישר, ואף פעם לא מצא הבדל."
          lead={
            <div className="reader-split">
              <p className="rank-lead">
                <b>{n(data.reader.avoided)}</b> פעמים השרת הסתדר לבד · <b>{n(data.reader.calls)}</b> פעמים נשאל Claude
              </p>
              {asked > 0 && (
                <div className="split-bar" role="img" aria-label={`השרת הסתדר לבד ב־${percent(data.reader.avoided, asked)} מהמקרים`}>
                  <span className="split-bar__alone" style={{ width: percent(data.reader.avoided, asked) }} />
                </div>
              )}
              {data.reader.calls > 0 && (
                <p className="muted small">שימוש: {n(data.reader.tokensIn)} יחידות נשלחו, {n(data.reader.tokensOut)} יחידות התקבלו.</p>
              )}
            </div>
          }
        >
          <FallbackByKind rows={data.reader.fallbackByKind} minCalls={data.reader.fallbackMinCalls} />
        </RankCard>
      </div>
      <DrillDown />
    </div>
  );
}

/** Per kind: when the server's reading was already enough, did Claude only confirm it, or catch something? */
function FallbackByKind({ rows, minCalls }: { rows: FallbackKind[]; minCalls: number }) {
  const { labels } = useApp();
  if (rows.length === 0) return null;
  return (
    <div className="stack" aria-label="לפי סוג טופס: כשהשרת קרא לבד מספיק טוב">
      <b className="small">כשהשרת כבר קרא את המסמך מספיק טוב, מה Claude עשה?</b>
      <ul className="fallback-kinds">
        {rows.map(row => (
          <li key={row.kind} className="small">
            <b>{kindLabel(labels, row.kind)}</b>
            {': '}
            {n(row.confirmed)} פעמים רק אישר · {n(row.caughtDifference)} פעמים מצא הבדל
            {row.staffWrongAfterConfirm > 0 && <> · {n(row.staffWrongAfterConfirm)} תוקנו בכל זאת על ידי הצוות</>}
            {' · '}
            {n(row.confirmedTokens)} יחידות שהיו נחסכות
            {row.candidate
              ? <span className="muted"> — אפשר לשקול לוותר על הבדיקה לסוג הזה</span>
              : <span className="muted"> — עוד לא{row.caughtDifference + row.staffWrongAfterConfirm === 0 && minCalls ? ` (צריך לפחות ${n(minCalls)} בדיקות)` : ''}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Kpi({ icon, value, label, sub, tone }: { icon: IconName; value: number; label: string; sub: string; tone?: string }) {
  return (
    <div className={'kpi' + (tone ? ` kpi--${tone}` : '')}>
      <span className="kpi__label"><Icon name={icon} size={18} />{label}</span>
      <b className="kpi__value">{n(value)}</b>
      <span className="kpi__sub">{sub}</span>
    </div>
  );
}

function RankCard({ icon, title, items, whole, empty, meaning, tone, lead, children }: {
  icon: IconName;
  title: string;
  items: { text: string; count: number }[];
  whole: number;
  empty: string;
  meaning: string;
  tone?: string;
  lead?: ReactNode;
  children?: ReactNode;
}) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, 5);
  const max = Math.max(whole, ...items.map(item => item.count), 1);
  return (
    <section className="card rank-card">
      <header className="card__header"><h2><Icon name={icon} />{title}</h2></header>
      <div className="card__body stack">
        {lead}
        {items.length ? (
          <ul className="rank">
            {shown.map(item => <RankLine key={item.text} text={item.text} count={item.count} max={max} tone={tone} value={n(item.count)} />)}
          </ul>
        ) : <p className="muted">{empty}</p>}
        {items.length > 5 && (
          <button type="button" className="link-btn small" onClick={() => setAll(v => !v)}>
            {all ? 'להציג פחות' : `להציג את כל ${items.length}`}
          </button>
        )}
        {children}
        <p className="rank-meaning"><Icon name="info" size={16} />{meaning}</p>
      </div>
    </section>
  );
}

function RankLine({ text, count, max, tone, value }: { text: string; count: number; max: number; tone?: string; value: string }) {
  const width = max ? Math.max(2, Math.round((count / max) * 100)) : 0;
  return (
    <li className="rank__line">
      <span className="rank__text">{text}</span>
      <span className="rank__value">{value}</span>
      <span className="rank__track" aria-hidden="true">
        <span className={'rank__bar' + (tone ? ` rank__bar--${tone}` : '')} style={{ width: `${width}%` }} />
      </span>
    </li>
  );
}

// ---------- CSV ----------

function CsvDownload() {
  const { busy, error, run } = useAction();
  async function download() {
    const blob = await run(async () => {
      const file = await analytics.exportCsv();
      if (!file) throw new Error('missing');
      return file;
    });
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `tik-learning-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="csv">
      <Button variant="secondary" icon="download" busy={busy} onClick={() => void download()}>הורדת הנתונים לאקסל (CSV)</Button>
      <span className="muted small">קודים ומספרים בלבד, בלי שמות ובלי תוכן של מסמכים. כל התקופה.</span>
      {error && <span className="field__error" role="alert">לא הצלחנו להוריד את הקובץ. נסו שוב בעוד רגע.</span>}
    </div>
  );
}

// ---------- drill-down ----------

const FILTERS: { id: DrillFilter; label: string }[] = [
  { id: 'failed', label: 'נכשלו' },
  { id: 'held', label: 'חיכו לבדיקה' },
  { id: 'corrected', label: 'הצוות תיקן' },
  { id: 'reader_used', label: 'נשאל Claude' },
];

const FILTER_EMPTY: Record<DrillFilter, string> = {
  failed: 'אין מסמכים שהעיבוד שלהם נכשל.',
  held: 'אין מסמכים שחיכו לבדיקה.',
  corrected: 'הצוות עוד לא תיקן מסמכים.',
  reader_used: 'Claude לא נשאל על אף מסמך.',
};

/** The one sentence for a row, chosen by what the list is about. */
function rowSentence(row: DrillRow, filter: DrillFilter): string {
  if (filter === 'corrected' && row.category) return correctionText(row.category);
  if (filter === 'reader_used' && row.readerOutcome) return `Claude: ${readerText(row.readerOutcome)}`;
  if (row.decisionCode) return decisionText(row.decisionCode);
  if (row.category) return correctionText(row.category);
  return 'אין פירוט';
}

function DrillDown() {
  const [filter, setFilter] = useState<DrillFilter>('held');
  const [extra, setExtra] = useState<{ rows: DrillRow[]; cursor: string | null } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const first = useLoad(async () => {
    setExtra(null);
    return analytics.documents(filter);
  }, [filter]);
  const more = useAction();

  const rows = [...(first.data?.rows ?? []), ...(extra?.rows ?? [])];
  const cursor = extra ? extra.cursor : first.data?.nextCursor ?? null;

  async function loadMore() {
    if (!cursor) return;
    const page = await more.run(() => analytics.documents(filter, cursor));
    if (page) setExtra(current => ({ rows: [...(current?.rows ?? []), ...page.rows], cursor: page.nextCursor }));
  }

  return (
    <section className="card">
      <header className="card__header"><h2><Icon name="file" />מסמכים לבדיקה מקרוב</h2></header>
      <div className="card__body stack">
        <Tabs variant="segmented" label="אילו מסמכים" idPrefix="drill" items={FILTERS} value={filter} onChange={setFilter} />
        <div {...tabPanelProps('drill', filter)}>
          {first.error && <Notice kind="error">{first.errorStatus === 404 ? 'הרשימה עוד לא זמינה בשרת הזה.' : first.error}</Notice>}
          {first.loading && !first.data && <p className="muted" role="status">טוענים את הרשימה…</p>}
          {first.data && !rows.length && <p className="muted">{FILTER_EMPTY[filter]}</p>}
          {rows.length > 0 && (
            <ul className="drill">
              {rows.map((row, index) => (
                // A document can appear twice (one row per processing attempt), so the key carries the position.
                <li key={`${row.documentId}-${index}`} className="drill__row">
                  <span className="drill__when" title={row.receivedAt ? formatFull(row.receivedAt) : undefined}>
                    {row.receivedAt ? formatWhen(row.receivedAt) : '—'}
                    <span className="muted small">{channelText(row.channel)}</span>
                  </span>
                  <span className="drill__say">{rowSentence(row, filter)}</span>
                  <span className="drill__verdict">
                    {row.judgeVerdict && verdictText(row.judgeVerdict) && (
                      <Status tone={row.judgeVerdict === 'pass' ? 'approved' : 'attention'} label={verdictText(row.judgeVerdict)} />
                    )}
                  </span>
                  <Button variant="secondary" onClick={() => setOpen(row.documentId)}>פתיחה</Button>
                </li>
              ))}
            </ul>
          )}
          {cursor && (
            <div className="row drill__more">
              <Button variant="quiet" busy={more.busy} onClick={() => void loadMore()}>עוד מסמכים</Button>
              {more.error && <span className="field__error">{more.error}</span>}
            </div>
          )}
        </div>
        <p className="rank-meaning"><Icon name="info" size={16} />לחיצה על "פתיחה" מציגה את המסמך כמו בדואר הנכנס, ושם אפשר גם לתקן אותו.</p>
      </div>
      {open && <DocumentPanel id={open} onClose={() => setOpen(null)} onChanged={() => void first.reload()} />}
    </section>
  );
}

// ---------- staff notes ----------

type NotesTab = 'open' | 'closed';

function NotesSection({ loaded }: { loaded: Loaded<StaffNote[]> }) {
  const { names } = useApp();
  const notify = useToast();
  const [tab, setTab] = useState<NotesTab>('open');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [failure, setFailure] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const all = loaded.data ?? [];
  const shown = all.filter(note => note.status === tab);
  const openCount = all.filter(note => note.status === 'open').length;

  async function close(note: StaffNote) {
    setBusyId(note.id);
    setFailure('');
    try {
      await notesApi.setStatus(note.id, 'closed');
      await loaded.reload();
      notify('סומן כטופל.');
    } catch (problem) {
      setFailure(messageOf(problem));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="stack learning__body">
      <p className="muted">מה שהצוות דיווח בכפתור "דיווח על בעיה". החדשים למעלה. הדיווחים נשארים בשרת של המשרד ולא נכללים בדוח הלמידה.</p>
      <Tabs
        variant="segmented"
        label="אילו דיווחים"
        idPrefix="notes"
        items={[{ id: 'open', label: 'פתוחים', count: openCount }, { id: 'closed', label: 'טופלו', count: all.length - openCount }]}
        value={tab}
        onChange={setTab}
      />
      <div {...tabPanelProps('notes', tab)} className="stack">
        {loaded.error && (
          <Notice kind="error" action={<Button variant="secondary" onClick={() => void loaded.reload()}>לנסות שוב</Button>}>
            {loaded.errorStatus === 404 ? 'הדיווחים עוד לא זמינים בשרת הזה.' : loaded.error}
          </Notice>
        )}
        {failure && <Notice kind="error">{failure}</Notice>}
        {loaded.loading && !loaded.data && <p className="muted loading-line" role="status">טוענים את הדיווחים…</p>}
        {loaded.data && !shown.length && (
          <EmptyState icon="flag" title={tab === 'open' ? 'אין דיווחים פתוחים' : 'עוד אין דיווחים שטופלו'}>
            {tab === 'open' ? 'כשמישהו בצוות ילחץ על "דיווח על בעיה", הדיווח יופיע כאן.' : 'דיווח שמסמנים כטופל עובר לכאן.'}
          </EmptyState>
        )}
        {shown.length > 0 && (
          <ul className="notes">
            {shown.map(note => (
              <li key={note.id} className={'note' + (note.status === 'closed' ? ' note--closed' : '')}>
                <div className="note__main">
                  <p className="note__text">{note.text}</p>
                  <span className="muted small">
                    {shortName(actorName(note.actorId, names))}
                    {note.at ? <> · <span title={formatFull(note.at)}>{formatWhen(note.at)}</span></> : null}
                    {note.documentId ? ' · על מסמך' : ' · על המערכת'}
                  </span>
                </div>
                <div className="note__actions">
                  {note.documentId && (
                    <Button variant="secondary" icon="file" onClick={() => setOpen(note.documentId)}>פתיחת המסמך</Button>
                  )}
                  {note.status === 'open' ? (
                    <Button variant="quiet" icon="check" busy={busyId === note.id} onClick={() => void close(note)}>סימון כטופל</Button>
                  ) : (
                    <Status tone="approved" label="סומן כטופל" />
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {open && <DocumentPanel id={open} onClose={() => setOpen(null)} onChanged={() => undefined} />}
    </div>
  );
}
