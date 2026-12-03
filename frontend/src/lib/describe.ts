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
  /** Shown prominently: the document names someone else. */
  warning?: string;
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
  const lineChoiceNeeded = (suggestion.requirement_options?.length ?? 0) > 0;
  return known && action && suggestion.confidence === 'high' && !lineChoiceNeeded;
}

/** `מאיה לוי ושל נועם כהן`: names joined for "ת״ז של …". */
function namesOf(candidates: { name: string }[]): string {
  const names = [...new Set(candidates.map(c => shortName(c.name)))];
  if (names.length <= 1) return names.join('');
  return names.slice(0, -1).join(', של ') + ' ושל ' + names[names.length - 1];
}

const HINT_WORDS: Record<string, string> = {
  sender: 'נשלח מהטלפון או מהמייל הרשומים של',
  staff_hint: 'סומן בהעלאה כמסמך של',
  line_owner: 'ברשימת החומרים יש שורה על שם',
  name_in_text: 'במסמך מופיע השם של',
};

/** `רמז: נשלח מהטלפון הרשום של נועם כהן`. A hint is never presented as proof. */
export function hintSentence(hint: { client: { name: string }; reason: string }): string {
  return `רמז: ${HINT_WORDS[hint.reason] ?? 'יש קשר ל'} ${shortName(hint.client.name)}`;
}

function describeSuggestion(item: InboxItem, suggestion: Suggestion): Pick<RowDescription, 'sentence' | 'primary' | 'secondary'> {
  const kindWord = suggestion.kind_label ?? 'המסמך';
  if (suggestion.action === 'new_client') {
    const id = suggestion.owner_identifier ? ` ${suggestion.owner_identifier}` : '';
    return {
      sentence: `במסמך מופיעה ת״ז${id} שלא נמצאת ברשימת הלקוחות.`,
      primary: { kind: 'open', label: 'לקוח חדש', focus: 'client' },
      secondary: false,
    };
  }
  if (suggestion.action === 'slot_taken') {
    const whose = suggestion.client ? ` של ${shortName(suggestion.client.name)}` : '';
    const year = suggestion.year ? ` לשנת ${suggestion.year}` : '';
    return {
      sentence: `כבר התקבל ${kindWord}${whose}${year}. צריך להחליט מה לעשות במסמך הזה.`,
      primary: { kind: 'open', label: 'בחירה מה לעשות', focus: 'client' },
      secondary: false,
    };
  }
  const candidates = suggestion.candidates ?? [];
  const hints = suggestion.hints ?? [];
  if (suggestion.action === 'choose_client' || !suggestion.client) {
    const open = { kind: 'open' as const, label: 'בחירת לקוח', focus: 'client' as const };
    if (candidates.length >= 2) {
      return { sentence: `במסמך מופיעות ת״ז של ${namesOf(candidates)}. צריך לבחור.`, primary: open, secondary: false };
    }
    if (candidates.length === 1) {
      return { sentence: `במסמך מופיעה ת״ז של ${shortName(candidates[0].name)}. כדאי לבדוק לפני השיוך.`, primary: open, secondary: false };
    }
    if (hints.length) {
      return { sentence: `לא נמצאה במסמך ת״ז של לקוח. ${hints.filter((hint, i) => hints.findIndex(other => other.client.id === hint.client.id) === i).slice(0, 2).map(hint => hintSentence(hint) + '.').join(' ')}`, primary: open, secondary: false };
    }
    const guess = suggestion.client;
    return {
      sentence: guess ? `אולי זה ${kindWord} של ${shortName(guess.name)}. כדאי לבדוק לפני השיוך.` : item.explanation || 'לא ברור של מי המסמך.',
      primary: open,
      secondary: false,
    };
  }
  const phrase = suggestionPhrase(suggestion);
  const restricted = item.status === 'restricted' ? ' הגיע בוואטסאפ, ולכן מחכה לאישור שלך.' : '';
  if (oneClickAllowed(suggestion) && !restricted && !item.identity_warning) {
    return {
      sentence: `נראה שזה ${phrase}.`,
      primary: { kind: 'assign', label: assignLabel(suggestion.action, suggestion.year) },
      secondary: true,
    };
  }
  return {
    sentence: `אולי זה ${phrase}.${restricted || (item.explanation ? ` ${item.explanation}` : ' כדאי לבדוק לפני השיוך.')}`,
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
  const warning = item.identity_warning?.text || undefined;
  const base = { what, whose, secondary: false, warning };
  switch (item.status) {
    case 'queued':
      return { ...base, sentence: 'המערכת בודקת איזה מסמך זה ושל מי הוא. זה לוקח כמה שניות.', primary: { kind: 'none' } };
    case 'restricted':
      if (item.suggestion) return { ...base, ...describeSuggestion(item, item.suggestion) };
      return { ...base, sentence: 'הגיע בוואטסאפ וצריך אישור שלך לפני שיוך.', primary: { kind: 'open', label: 'בדיקה ושיוך', focus: 'client' } };
    case 'needs_matching':
      if (item.suggestion) return { ...base, ...describeSuggestion(item, item.suggestion) };
      return { ...base, sentence: item.explanation || 'לא הצלחנו לזהות של מי המסמך.', primary: { kind: 'open', label: 'בחירת לקוח', focus: 'client' } };
    case 'review':
      return { ...base, sentence: filedSentence(item, names), primary: { kind: 'open', label: 'פתיחה ובדיקה', focus: 'review' } };
    case 'superseded':
      return { ...base, sentence: 'הוחלף בגרסה חדשה של אותו מסמך.', primary: { kind: 'open', label: 'פתיחה' } };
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
    case 'moved':
      return { ...base, sentence: item.explanation || 'הועבר לתיק אחר.', primary: { kind: 'open', label: 'פתיחה' } };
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
