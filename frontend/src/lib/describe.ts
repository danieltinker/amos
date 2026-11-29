// Turns an inbox item into one plain sentence and one action, as in spec §11.
import type { InboxItem, Suggestion } from '../types';
import { actorName, CHANNEL_LABEL, channelOf, shortName } from './copy';

export type RowAction =
  | { kind: 'assign'; label: string }
  | { kind: 'open'; label: string; focus?: 'client' | 'review' }
  | { kind: 'restore'; label: string }
  | { kind: 'none' };

export interface RowDescription {
  what: string;
  whose: string;
  sentence: string;
  primary: RowAction;
  /** "זה לא נכון" next to a confident suggestion. */
  secondary: boolean;
}

export function whatOf(item: Pick<InboxItem, 'kind' | 'kind_label' | 'year'>): string {
  if (!item.kind) return 'מסמך שלא זוהה';
  const label = item.kind_label ?? 'מסמך';
  return item.year ? `${label} · ${item.year}` : label;
}

/** `טופס 106 של מאיה לוי לשנת 2025` from whatever the suggestion knows. */
export function suggestionPhrase(suggestion: Suggestion): string {
  const parts = [suggestion.kind_label ?? 'מסמך'];
  if (suggestion.client) parts.push(`של ${shortName(suggestion.client.name)}`);
  if (suggestion.year) parts.push(`לשנת ${suggestion.year}`);
  return parts.join(' ');
}

/** The button label that says what will happen: open a case, add to the list, or just file. */
export function assignLabel(action: Suggestion['action'], year: number | null): string {
  if (action === 'open_case') return year ? `פתיחת תיק ${year} ושיוך` : 'פתיחת תיק ושיוך';
  if (action === 'add_requirement') return 'הוספה לרשימת החומרים ושיוך';
  return 'שיוך לתיק';
}

function oneClickAllowed(suggestion: Suggestion): boolean {
  const known = Boolean(suggestion.client && suggestion.kind && suggestion.year);
  const action = ['assign', 'add_requirement', 'open_case'].includes(suggestion.action);
  return known && action && suggestion.confidence === 'high';
}

function describeSuggestion(item: InboxItem, suggestion: Suggestion): Pick<RowDescription, 'sentence' | 'primary' | 'secondary'> {
  if (suggestion.action === 'new_client') {
    const id = suggestion.owner_identifier ? ` ${suggestion.owner_identifier}` : '';
    return {
      sentence: `במסמך מופיעה ת״ז${id} שלא נמצאת ברשימת הלקוחות.`,
      primary: { kind: 'open', label: 'לקוח חדש', focus: 'client' },
      secondary: false,
    };
  }
  if (suggestion.action === 'choose_client' || !suggestion.client) {
    return {
      sentence: 'יש כמה לקוחות שיכולים להתאים. צריך לבחור את הנכון.',
      primary: { kind: 'open', label: 'בחירת לקוח', focus: 'client' },
      secondary: false,
    };
  }
  const phrase = suggestionPhrase(suggestion);
  const restricted = item.status === 'restricted' ? ' הגיע בוואטסאפ, ולכן מחכה לאישור שלך.' : '';
  if (oneClickAllowed(suggestion) && !restricted) {
    return {
      sentence: `נראה שזה ${phrase}.`,
      primary: { kind: 'assign', label: assignLabel(suggestion.action, suggestion.year) },
      secondary: true,
    };
  }
  return {
    sentence: `אולי זה ${phrase}.${restricted || ' כדאי להציץ לפני השיוך.'}`,
    primary: { kind: 'open', label: 'בדיקה ושיוך', focus: 'client' },
    secondary: false,
  };
}

function filedSentence(item: InboxItem, names: Record<string, string>): string {
  const owner = item.client ? shortName(item.client.name) : 'הלקוח';
  if (item.assigned_by === 'auto' || !item.assigned_by) return `שויך לתיק של ${owner} אוטומטית.`;
  if (item.assigned_by === 'client' || item.source === 'portal') return `הגיע מהפורטל לתיק של ${owner}.`;
  const name = item.assigned_by_name ?? actorName(item.assigned_by, names);
  return `שויך לתיק של ${owner} על ידי ${shortName(name)}.`;
}

/** Staff see the reason (`dismiss_reason`); older servers only send a neutral `explanation`. */
export function dismissedSentence(item: Pick<InboxItem, 'dismiss_reason' | 'explanation'>): string {
  if (item.dismiss_reason) return `סומן כלא רלוונטי: ${item.dismiss_reason}`;
  return item.explanation?.trim() || 'סומן כלא רלוונטי.';
}

export function describeItem(item: InboxItem, names: Record<string, string> = {}): RowDescription {
  const what = whatOf(item.kind ? item : { kind: item.suggestion?.kind ?? null, kind_label: item.suggestion?.kind_label ?? null, year: item.suggestion?.year ?? null });
  // Said once: the owner's name when filed, otherwise the sentence below speaks for itself.
  const whose = item.client ? shortName(item.client.name) : '';
  const base = { what, whose, secondary: false };
  switch (item.status) {
    case 'queued':
      return { ...base, sentence: 'המערכת בודקת איזה מסמך זה ושל מי הוא. זה לוקח כמה שניות.', primary: { kind: 'none' } };
    case 'restricted':
      if (item.suggestion) return { ...base, ...describeSuggestion(item, item.suggestion) };
      return { ...base, sentence: 'הגיע בוואטסאפ וצריך אישור שלך לפני שיוך.', primary: { kind: 'open', label: 'בדיקה ושיוך', focus: 'client' } };
    case 'needs_matching':
      if (item.suggestion) return { ...base, ...describeSuggestion(item, item.suggestion) };
      return { ...base, sentence: 'לא הצלחנו לזהות של מי המסמך.', primary: { kind: 'open', label: 'בחירת לקוח', focus: 'client' } };
    case 'review':
      return { ...base, sentence: filedSentence(item, names), primary: { kind: 'open', label: 'פתיחה ובדיקה', focus: 'review' } };
    case 'needs_completion':
      return {
        ...base,
        sentence: item.explanation ? `ביקשנו השלמה: ${item.explanation}` : 'ביקשנו מהלקוח השלמה.',
        primary: { kind: 'open', label: 'פתיחה', focus: 'review' },
      };
    case 'approved':
      return { ...base, sentence: `נבדק ואושר בתיק של ${whose}.`, primary: { kind: 'open', label: 'פתיחה' } };
    case 'dismissed':
      return { ...base, sentence: dismissedSentence(item), primary: { kind: 'restore', label: 'החזרה לטיפול' } };
    case 'superseded':
      return { ...base, sentence: 'הוחלף בגרסה חדשה של אותו מסמך.', primary: { kind: 'open', label: 'פתיחה' } };
  }
}

/** `מאיה לוי (מייל)`, `050-0000001`, or just the channel when nobody is known. */
export function senderOf(item: InboxItem): string {
  const channel = CHANNEL_LABEL[channelOf(item.channel, item.source)];
  if (item.sender_label) return item.sender_label;
  if (item.meta.from_name) return item.meta.from_name;
  if (item.sender) return item.sender;
  return channel === 'נמסר במשרד' ? 'הוסף במשרד' : 'שולח לא ידוע';
}
