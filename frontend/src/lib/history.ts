// History entries (`GET /api/history`) rendered as sentences, for example
// `מאיה לוי — טופס 106 שויך לתיק 2025 על ידי רונית`. Passive voice, so the sentence reads the same
// whoever did the work. Unknown actions still read as a sentence, never as a code.
import type { HistoryEntry } from '../types';
import { shortName } from './copy';

/** Keeps a Latin file name readable inside a Hebrew sentence (first-strong isolate). */
export function isolate(text: string): string {
  return '⁨' + text + '⁩';
}

function detail(entry: HistoryEntry, key: string): string {
  const value = entry.details?.[key];
  return value === undefined || value === null || typeof value === 'object' ? '' : String(value);
}

function byWhom(entry: HistoryEntry): string {
  const name = entry.actor_name ?? '';
  if (!name || name === 'המערכת') return 'אוטומטית';
  return `על ידי ${shortName(name)}`;
}

function documentWord(entry: HistoryEntry): string {
  if (entry.document?.kind_label) return entry.document.kind_label;
  if (entry.document?.filename) return isolate(entry.document.filename);
  return 'מסמך';
}

function fileWord(entry: HistoryEntry): string {
  return entry.document?.filename ? isolate(entry.document.filename) : 'מסמך';
}

const WHERE: Record<string, string> = { portal: 'מהפורטל', paper: 'במשרד', office: 'במשרד', whatsapp: 'בוואטסאפ', email: 'במייל' };

function withReason(entry: HistoryEntry, text: string): string {
  const reason = detail(entry, 'reason');
  return reason ? `${text}: ${reason}` : text;
}

function sentenceBody(entry: HistoryEntry): string {
  const by = byWhom(entry);
  const year = entry.year ? ` ${entry.year}` : '';
  switch (entry.action) {
    case 'client_created':
      return `לקוח חדש נפתח ${by}`;
    case 'client_updated':
      return `הפרטים עודכנו ${by}`;
    case 'case_opened':
    case 'case_created':
      return `נפתח תיק לשנת${year} ${by}`;
    case 'requirement_added':
      return `מסמך נוסף לרשימת החומרים ${by}`;
    case 'requirement_waived':
      return withReason(entry, `מסמך מהרשימה סומן כלא נדרש ${by}`);
    case 'not_required_requested':
      return withReason(entry, 'הלקוח כתב למשרד על מסמך מהרשימה');
    case 'client_request_resolved':
      return `נענתה הפנייה של הלקוח ${by}`;
    case 'document_stored':
      return `${fileWord(entry)} התקבל ${WHERE[detail(entry, 'channel')] ?? WHERE[detail(entry, 'source')] ?? ''}`.trim();
    case 'duplicate_received':
      return `${fileWord(entry)} נשלח שוב. זה אותו קובץ, ולא נשמר פעם שנייה`;
    case 'document_processed':
      return detail(entry, 'status') === 'review' ? `${documentWord(entry)} שויך לתיק${year} אוטומטית` : `${fileWord(entry)} נקרא ומחכה לשיוך`;
    case 'document_assigned':
      return `${documentWord(entry)} שויך לתיק${year} ${by}`;
    case 'document_unassigned':
      return `${documentWord(entry)} הוצא מהתיק ${by}`;
    case 'document_dismissed':
      return withReason(entry, `${fileWord(entry)} סומן כלא רלוונטי ${by}`);
    case 'document_restored':
      return `${fileWord(entry)} הוחזר לטיפול ${by}`;
    case 'contact_granted':
      return `איש קשר מורשה קיבל גישה לתיק ${by}`;
    case 'document_reanalysis_requested':
    case 'document_reanalyzed':
      return `${fileWord(entry)} נקרא שוב ${by}`;
    case 'document_superseded':
      return `${fileWord(entry)} הוחלף בגרסה חדשה ${by}`;
    case 'document_reopened':
      return withReason(entry, `האישור של ${documentWord(entry)} בוטל ${by}`);
    case 'identity_override':
      return withReason(entry, `${documentWord(entry)} שויך למרות ת״ז אחרת במסמך ${by}`);
    case 'intake_acknowledged':
    case 'problem_acknowledged':
      return `בעיה בקליטה סומנה כטופלה ${by}`;
    case 'document_approve':
      return `${documentWord(entry)}${year} נבדק ואושר ${by}`;
    case 'document_request_completion':
      return `נשלחה בקשת השלמה ל${documentWord(entry)} ${by}`;
    case 'contact_added':
    case 'contact_created':
    case 'contact_enrolled':
      return `נוסף איש קשר מורשה ${by}`;
    case 'contact_updated':
      return `פרטי איש קשר מורשה עודכנו ${by}`;
    case 'import_applied':
      return `רשימת הלקוחות עודכנה מקובץ ${by}`;
    case 'packet_prepared':
      return `הוכנה העברת נתונים לבדיקה (לירם, מצב בדיקה) ${by}`;
    case 'packet_approved':
      return `העברת נתונים לבדיקה אושרה ${by}`;
    case 'simulator_executed':
      return `העברת נתונים הורצה בכלי הבדיקה של לירם ${by}`;
    case 'simulator_read_back':
      return `תוצאת ההעברה נבדקה שוב בכלי הבדיקה של לירם ${by}`;
    case 'staff.login':
      return `כניסה למערכת ${by.replace('על ידי ', 'של ')}`;
    case 'staff.login_failed':
      return 'ניסיון כניסה שלא הצליח';
    case 'staff.password_changed':
      return `הסיסמה הוחלפה ${by}`;
    case 'staff.mfa_enabled':
      return `הופעלה אפליקציית אימות ${by}`;
    case 'staff.mfa_disabled':
      return `כובתה אפליקציית אימות ${by}`;
    case 'staff_user.created':
      return `נוסף משתמש למשרד ${by}`;
    case 'staff_user.updated':
      return `פרטי משתמש במשרד עודכנו ${by}`;
    default:
      if (entry.action.startsWith('staff')) return `שינוי בחשבון משתמש ${by}`;
      return `עדכון במערכת ${by}`;
  }
}

export function historySentence(entry: HistoryEntry): string {
  const body = sentenceBody(entry);
  return entry.client ? `${shortName(entry.client.name)} — ${body}` : body;
}
