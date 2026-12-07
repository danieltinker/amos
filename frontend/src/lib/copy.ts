// Every user-facing label for statuses, channels and people, in one place.
import type {
  Channel,
  DocumentSource,
  DocumentStatus,
  EntityType,
  RequirementStatus,
  Sector,
} from '../types';

export type Tone = 'missing' | 'received' | 'approved' | 'attention' | 'neutral' | 'busy';

export const CHANNEL_LABEL: Record<Channel, string> = {
  email: 'מייל',
  whatsapp: 'וואטסאפ',
  portal: 'פורטל',
  paper: 'נמסר במשרד',
};

export function channelOf(channel: Channel | '', source: DocumentSource): Channel {
  if (channel) return channel;
  if (source === 'portal') return 'portal';
  if (source === 'whatsapp') return 'whatsapp';
  if (source === 'email') return 'email';
  return 'paper';
}

export const REQUIREMENT_STATUS: Record<RequirementStatus, { label: string; tone: Tone }> = {
  missing: { label: 'עוד לא התקבל', tone: 'missing' },
  received: { label: 'התקבל · מחכה לבדיקה', tone: 'received' },
  approved: { label: 'נבדק ואושר', tone: 'approved' },
  not_required: { label: 'לא נדרש', tone: 'neutral' },
  needs_completion: { label: 'נדרשת השלמה', tone: 'attention' },
};

export const PORTAL_REQUIREMENT_STATUS: Record<RequirementStatus, { label: string; tone: Tone }> = {
  missing: { label: 'חסר', tone: 'missing' },
  received: { label: 'הגיע למשרד', tone: 'received' },
  approved: { label: 'נבדק במשרד', tone: 'approved' },
  not_required: { label: 'לא נדרש', tone: 'neutral' },
  needs_completion: { label: 'צריך להשלים', tone: 'attention' },
};

export const DOCUMENT_STATUS: Record<DocumentStatus, { label: string; tone: Tone }> = {
  queued: { label: 'קוראים את המסמך…', tone: 'busy' },
  needs_matching: { label: 'מחכה לשיוך', tone: 'attention' },
  restricted: { label: 'מחכה לאישור שלך', tone: 'attention' },
  review: { label: 'שויך · מחכה לבדיקה', tone: 'received' },
  needs_completion: { label: 'ביקשנו השלמה', tone: 'attention' },
  approved: { label: 'נבדק ואושר', tone: 'approved' },
  superseded: { label: 'הוחלף בגרסה חדשה', tone: 'neutral' },
  dismissed: { label: 'לא רלוונטי', tone: 'neutral' },
  moved: { label: 'הועבר לתיק אחר', tone: 'neutral' },
};

/** What a client sees about one of their uploads. Nothing about matching or analysis. */
export const PORTAL_DOCUMENT_STATUS: Record<DocumentStatus, string> = {
  queued: 'התקבל במשרד',
  needs_matching: 'התקבל במשרד',
  restricted: 'התקבל במשרד',
  review: 'התקבל במשרד',
  needs_completion: 'המשרד ביקש השלמה',
  approved: 'נבדק במשרד',
  superseded: 'הוחלף בגרסה חדשה',
  dismissed: 'התקבל במשרד',
  moved: 'התקבל במשרד',
};

export const ENTITY_TYPES: [EntityType, string][] = [
  ['person', 'אדם פרטי'],
  ['business', 'עוסק'],
  ['couple', 'בני זוג'],
  ['partnership', 'שותפות'],
  ['company', 'חברה'],
];

export const SECTORS: [Sector, string][] = [
  ['services', 'שירותים'],
  ['shop', 'חנות'],
  ['other', 'אחר'],
];

export function entityLabel(value: EntityType): string {
  return ENTITY_TYPES.find(([key]) => key === value)?.[1] ?? '';
}

export function sectorLabel(value: Sector): string {
  return SECTORS.find(([key]) => key === value)?.[1] ?? '';
}

/** A readable name for whoever did something. Staff names come from /api/me or the users list. */
export function actorName(actor: string, names: Record<string, string> = {}): string {
  if (names[actor]) return names[actor];
  const test = /^test-employee-(\d)$/.exec(actor);
  if (test) return `עובדת בדיקה ${test[1]}`;
  if (actor === 'worker' || actor === 'auto' || actor === 'system') return 'המערכת';
  if (actor === 'client') return 'הלקוח';
  return 'משתמש במשרד';
}

/** Seeded demo names carry a ` · דוגמה` suffix; the clean name reads better inside sentences. */
export function shortName(name: string): string {
  return name.replace(/\s*·\s*דוגמה$/, '');
}

/** No person's ID number was found in the document (`identity_note: 'no_id_found'`): a red flag,
 *  shown on the document panel and on its row in every list, filed or not. */
export const NO_ID_FOUND = 'לא נמצאה ת״ז במסמך. בדקו בעין של מי המסמך לפני ששומרים או מאשרים אותו.';
export const NO_ID_FOUND_SHORT = 'לא נמצאה ת״ז במסמך';
