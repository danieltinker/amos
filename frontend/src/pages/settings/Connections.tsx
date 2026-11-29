import { operations } from '../../api';
import { Icon, type IconName } from '../../components/Icon';
import { Notice } from '../../components/Notice';
import { Status } from '../../components/Status';
import type { Tone } from '../../lib/copy';
import { formatWhen } from '../../lib/format';
import { useLoad } from '../../lib/hooks';
import { useApp } from '../../lib/app';
import type { Connection, ConnectionId, ConnectionState } from '../../types';

const STATE: Record<ConnectionState, { tone: Tone; label: string }> = {
  connected: { tone: 'approved', label: 'מחובר' },
  manual_only: { tone: 'neutral', label: 'העלאה ידנית' },
  error: { tone: 'missing', label: 'יש תקלה' },
  simulator: { tone: 'attention', label: 'מצב בדיקה' },
  off: { tone: 'neutral', label: 'כבוי' },
};

const ICONS: Record<ConnectionId, IconName> = { email: 'mail', whatsapp: 'whatsapp', analysis: 'search', liram: 'link', storage: 'folder', scanner: 'shield' };

/** What it takes to connect, and who does it. Matches docs/DEPLOYMENT.md, EMAIL_INTAKE.md and WHATSAPP_INTAKE.md. */
const TO_CONNECT: Partial<Record<ConnectionId, string>> = {
  email:
    'מי שהתקין את המערכת מחבר תיבת מייל ייעודית למסמכים, עם סיסמת אפליקציה מספק המייל. המערכת רק קוראת ממנה, ולא מוחקת ולא מזיזה הודעות. ' +
    'עד אז: שומרים את ההודעה (קובץ ‎.eml‎) או את הקבצים המצורפים, ומוסיפים ב"הוספת מסמכים" ← "במייל".',
  whatsapp:
    'מי שהתקין את המערכת מחבר מספר וואטסאפ עסקי רשמי, קודם מספר בדיקה נפרד. העברת המספר של המשרד היא החלטה נפרדת של המשרד. ' +
    'עד אז: שומרים את הקבצים מהשיחה ומוסיפים ב"הוספת מסמכים" ← "בוואטסאפ".',
  analysis: 'המסמכים נקראים בשרת של המשרד. שום מסמך לא נשלח לשירות חיצוני בלי החלטה מפורשת של המשרד והגדרה של מי שהתקין את המערכת.',
  liram: 'אין חיבור ללירם. חיבור יגיע רק אחרי ממשק מוסכם עם לירם ואישור נפרד של המשרד.',
  scanner: 'מי שהתקין את המערכת יכול להפעיל בדיקת וירוסים לכל קובץ שנכנס. כשהיא פועלת, קובץ חשוד לא נשמר.',
};

/** What the counts mean on each card (the server gives one meaning per card). */
const COUNT_LABELS: Record<string, Record<string, string>> = {
  channel: { today: 'הגיעו היום', week: 'הגיעו השבוע', pending: 'מחכים לשיוך', failed: 'בעיות פתוחות' },
  analysis: { today: 'נקראו היום', week: 'נקראו השבוע', pending: 'מחכים לקריאה', failed: 'לא נקראו' },
  storage: { today: 'נשמרו היום', week: 'נשמרו השבוע' },
};

function countLabels(id: ConnectionId): Record<string, string> {
  if (id === 'email' || id === 'whatsapp') return COUNT_LABELS.channel;
  return COUNT_LABELS[id] ?? {};
}

function ConnectionCard({ connection, isAdmin }: { connection: Connection; isAdmin: boolean }) {
  const state = STATE[connection.state];
  const counts = Object.entries(connection.counts ?? {});
  return (
    <article className="card card--padded connection">
      <div className="connection__head">
        <span className="connection__icon"><Icon name={ICONS[connection.id] ?? 'link'} size={24} /></span>
        <h2 className="grow">{connection.label}</h2>
        <Status tone={state.tone} label={state.label} />
      </div>
      <p>{connection.detail}</p>
      {connection.last_error && <Notice kind="error">{connection.last_error}</Notice>}
      {connection.last_success_at && <p className="muted small">עבד לאחרונה: {formatWhen(connection.last_success_at)}</p>}
      {counts.length > 0 && (
        <p className="muted small">{counts.filter(([key]) => countLabels(connection.id)[key]).map(([key, value]) => `${countLabels(connection.id)[key]}: ${value}`).join(' · ')}</p>
      )}
      {(connection.state !== 'connected' || connection.id === 'analysis') && TO_CONNECT[connection.id] && <p className="connection__how">{TO_CONNECT[connection.id]}</p>}
      {isAdmin && (connection.technical?.detail || connection.technical?.last_error) && (
        <details className="disclosure connection__technical">
          <summary><Icon name="chevron" size={16} />פרטים טכניים</summary>
          {connection.technical.detail && <p>{connection.technical.detail}</p>}
          {connection.technical.last_error && <p>{connection.technical.last_error}</p>}
        </details>
      )}
    </article>
  );
}

export function Connections() {
  const list = useLoad(() => operations.connections(), []);
  const { isAdmin } = useApp();
  return (
    <div className="stack">
      <div>
        <h2 className="section-title">חיבורים</h2>
        <p className="muted">מאיפה מסמכים מגיעים למערכת, ומה מחובר עכשיו.</p>
      </div>
      {list.error && <Notice kind="error">{list.error}</Notice>}
      <div className="connection-grid">
        {(list.data ?? []).map(connection => <ConnectionCard key={connection.id} connection={connection} isAdmin={isAdmin} />)}
      </div>
    </div>
  );
}
