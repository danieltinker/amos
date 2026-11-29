import { operations } from '../../api';
import { Icon, type IconName } from '../../components/Icon';
import { Notice } from '../../components/Notice';
import { Status } from '../../components/Status';
import type { Tone } from '../../lib/copy';
import { formatWhen } from '../../lib/format';
import { useLoad } from '../../lib/hooks';
import type { Connection, ConnectionId, ConnectionState } from '../../types';

const STATE: Record<ConnectionState, { tone: Tone; label: string }> = {
  connected: { tone: 'approved', label: 'מחובר' },
  manual_only: { tone: 'neutral', label: 'העלאה ידנית' },
  error: { tone: 'missing', label: 'יש תקלה' },
  simulator: { tone: 'attention', label: 'מצב בדיקה' },
};

const ICONS: Record<ConnectionId, IconName> = { email: 'mail', whatsapp: 'whatsapp', analysis: 'search', liram: 'link', storage: 'folder' };

/** What it takes to connect, in words the office can pass on to whoever installs the system. */
const TO_CONNECT: Partial<Record<ConnectionId, string>> = {
  email: 'כדי לחבר: כתובת תיבת המייל של המשרד, שם משתמש וסיסמת אפליקציה. מי שמתקין את המערכת מגדיר אותם לפי מדריך ההתקנה. עד אז, שומרים את הקבצים מהמייל ומוסיפים אותם ב"הוספת מסמכים".',
  whatsapp: 'כדי לחבר: חשבון וואטסאפ עסקי רשמי (WhatsApp Business Platform) ומספר בדיקה נפרד. העברת המספר של המשרד היא החלטה נפרדת. עד אז, שומרים את הקבצים מהשיחה ומוסיפים אותם ב"הוספת מסמכים".',
  analysis: 'המסמכים נקראים בשרת של המשרד. שום מסמך לא נשלח לשירות חיצוני בלי אישור מפורש בהגדרות.',
  liram: 'אין חיבור ללירם. לפני חיבור צריך ממשק מוסכם עם לירם ואישור נפרד של המשרד.',
};

const COUNT_LABELS: Record<string, string> = {
  today: 'היום',
  week: 'השבוע',
  pending: 'ממתינים',
  failed: 'נכשלו',
  documents: 'מסמכים',
  messages: 'הודעות',
};

function ConnectionCard({ connection }: { connection: Connection }) {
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
        <p className="muted small">{counts.map(([key, value]) => `${COUNT_LABELS[key] ?? key}: ${value}`).join(' · ')}</p>
      )}
      {connection.state !== 'connected' && TO_CONNECT[connection.id] && <p className="connection__how">{TO_CONNECT[connection.id]}</p>}
    </article>
  );
}

export function Connections() {
  const list = useLoad(() => operations.connections(), []);
  return (
    <div className="stack">
      <div>
        <h2 className="section-title">חיבורים</h2>
        <p className="muted">מאיפה מסמכים מגיעים למערכת, ומה מחובר עכשיו.</p>
      </div>
      {list.error && <Notice kind="error">{list.error}</Notice>}
      <div className="connection-grid">
        {(list.data ?? []).map(connection => <ConnectionCard key={connection.id} connection={connection} />)}
      </div>
    </div>
  );
}
