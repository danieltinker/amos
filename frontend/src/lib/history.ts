// Audit entries rendered as sentences (`מאיה לוי — טופס 106 שויך לתיק 2025 על ידי רונית`), not codes.
// Sentences are passive so they read the same whoever did the work.
import type { AuditEntry, CaseData, CaseDocument, Catalog } from '../types';
import { actorName, shortName } from './copy';

/** What the history page knows about object ids, built from /api/cases and /api/documents. */
export interface HistoryIndex {
  clientName: Record<string, string>;
  caseInfo: Record<string, { client: string; year: number }>;
  requirement: Record<string, { client: string; year: number; label: string }>;
  document: Record<string, { filename: string; client: string; year: number | null; label: string | null }>;
  batchNames?: Record<string, string>;
}

export function buildHistoryIndex(cases: CaseData[], docs: CaseDocument[], labels: Catalog): HistoryIndex {
  const index: HistoryIndex = { clientName: {}, caseInfo: {}, requirement: {}, document: {} };
  for (const item of cases) {
    const client = shortName(item.name);
    index.clientName[item.client_id] = client;
    index.caseInfo[item.id] = { client, year: item.year };
    for (const requirement of item.requirements) {
      index.requirement[requirement.id] = { client, year: item.year, label: requirement.label };
    }
  }
  for (const doc of docs) {
    const owner = doc.case_id ? index.caseInfo[doc.case_id] : undefined;
    const requirement = doc.requirement_id ? index.requirement[doc.requirement_id] : undefined;
    const proposalKind = (doc.proposal as { kind?: string } | undefined)?.kind;
    index.document[doc.id] = {
      filename: doc.filename,
      client: owner?.client ?? '',
      year: owner?.year ?? null,
      label: requirement?.label ?? (proposalKind ? labels[proposalKind] ?? null : null),
    };
  }
  return index;
}

/** Keeps a Latin file name readable inside a Hebrew sentence. */
function isolate(text: string): string {
  return '\u2068' + text + '\u2069';
}

function detail(entry: AuditEntry, key: string): string {
  const value = entry.details?.[key];
  return value === undefined || value === null ? '' : String(value);
}

function byWhom(entry: AuditEntry, names: Record<string, string>): string {
  const name = actorName(entry.actor, names);
  return name === 'המערכת' ? 'אוטומטית' : `על ידי ${shortName(name)}`;
}

function documentPhrase(index: HistoryIndex, id: string): { who: string; what: string } {
  const doc = index.document[id];
  if (!doc) return { who: '', what: 'מסמך' };
  return { who: doc.client, what: doc.label ?? isolate(doc.filename) };
}

function prefixed(who: string, sentence: string): string {
  return who ? `${who} — ${sentence}` : sentence;
}

const SOURCE_WORD: Record<string, string> = { portal: 'מהפורטל', office: 'במשרד', whatsapp: 'בוואטסאפ', email: 'במייל' };

/** One readable sentence per audit entry. Unknown actions still read as a sentence. */
export function historySentence(entry: AuditEntry, index: HistoryIndex, names: Record<string, string>, labels: Catalog): string {
  const by = byWhom(entry, names);
  const id = entry.object_id;
  const doc = documentPhrase(index, id);
  const requirement = index.requirement[id];
  const caseInfo = index.caseInfo[id];
  switch (entry.action) {
    case 'client_created':
      return `לקוח חדש נפתח: ${index.clientName[id] ?? 'לקוח'} — ${by}`;
    case 'client_updated':
      return prefixed(index.clientName[id] ?? '', `הפרטים עודכנו ${by}`);
    case 'case_opened':
      return prefixed(caseInfo?.client ?? '', `נפתח תיק לשנת ${caseInfo?.year ?? ''} ${by}`);
    case 'requirement_added': {
      const kind = labels[detail(entry, 'kind')] ?? 'מסמך';
      return prefixed(caseInfo?.client ?? '', `${kind} נוסף לרשימת החומרים ${caseInfo ? `של ${caseInfo.year} ` : ''}${by}`);
    }
    case 'requirement_waived':
      return prefixed(requirement?.client ?? '', `${requirement?.label ?? 'מסמך'} סומן כלא נדרש ${by}: ${detail(entry, 'reason')}`);
    case 'not_required_requested':
      return prefixed(requirement?.client ?? '', `הלקוח כתב שאין לו ${requirement?.label ?? 'את המסמך'}: ${detail(entry, 'reason')}`);
    case 'document_stored': {
      const source = SOURCE_WORD[detail(entry, 'source')] ?? '';
      return prefixed(doc.who, `${isolate(index.document[id]?.filename ?? 'מסמך')} התקבל ${source}`.trim());
    }
    case 'duplicate_received':
      return prefixed(doc.who, `${isolate(index.document[id]?.filename ?? 'מסמך')} נשלח שוב. זה אותו קובץ, ולא נשמר פעם שנייה`);
    case 'document_processed':
      return detail(entry, 'status') === 'review'
        ? prefixed(doc.who, `${doc.what} שויך לתיק ${index.document[id]?.year ?? ''} אוטומטית`)
        : prefixed(doc.who, `${isolate(index.document[id]?.filename ?? 'מסמך')} נקרא ומחכה לשיוך`);
    case 'document_assigned':
      return prefixed(doc.who, `${doc.what} שויך לתיק ${index.document[id]?.year ?? ''} ${by}`);
    case 'document_unassigned':
      return prefixed(doc.who, `${doc.what} הוצא מהתיק ${by}`);
    case 'document_dismissed':
      return prefixed(doc.who, `${isolate(index.document[id]?.filename ?? 'מסמך')} סומן כלא רלוונטי ${by}${detail(entry, 'reason') ? `: ${detail(entry, 'reason')}` : ''}`);
    case 'document_approve':
      return prefixed(doc.who, `${doc.what} ${index.document[id]?.year ?? ''} נבדק ואושר ${by}`);
    case 'document_request_completion':
      return prefixed(doc.who, `נשלחה בקשת השלמה ל${doc.what} ${by}`);
    case 'contact_added':
      return prefixed(index.clientName[detail(entry, 'client_id')] ?? '', `נוסף איש קשר מורשה ${by}`);
    case 'import_applied':
      return `רשימת הלקוחות עודכנה מקובץ ${by}: ${detail(entry, 'added') || 0} לקוחות חדשים, ${detail(entry, 'absent_retained') || 0} שלא הופיעו בקובץ נשארו`;
    case 'packet_prepared':
      return `${caseInfo?.client ? caseInfo.client + ' — ' : ''}הוכנה העברת נתונים לבדיקה (לירם, מצב בדיקה) ${by}`;
    case 'packet_approved':
      return `העברת נתונים לבדיקה אושרה ${by}`;
    case 'simulator_executed':
      return `העברת נתונים הורצה בכלי הבדיקה של לירם ${by}`;
    case 'simulator_read_back':
      return `תוצאת ההעברה נבדקה שוב בכלי הבדיקה של לירם ${by}`;
    case 'staff_login':
      return `${shortName(actorName(entry.actor, names))} נכנס/ה למערכת`;
    default:
      return `${doc.who ? doc.who + ' — ' : ''}עדכון במערכת ${by}`;
  }
}

