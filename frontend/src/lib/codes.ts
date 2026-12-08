// Every code the v0.3 endpoints return, in plain Hebrew, in one place. A code that is not listed
// here never reaches the screen as it is: it reads as a neutral sentence instead.
import { CHANNEL_LABEL } from './copy';

type Table = Record<string, string>;

function from(table: Table, fallback: string) {
  return (code: string | null | undefined): string => (code && Object.prototype.hasOwnProperty.call(table, code) ? table[code] : fallback);
}

/** Whether a code has its own sentence (so a screen can group unknown codes under one line). */
function known(table: Table) {
  return (code: string | null | undefined): boolean => Boolean(code && Object.prototype.hasOwnProperty.call(table, code));
}

// The tables below list exactly the codes the backend can return, no more and no less:
// tests/test_v03_integration.py compares each table with the backend's own lists and fails when
// either side gains a code the other does not have.

// ---------- why a document waited for a person (decision / explanation codes) ----------
// Backend: 'filed' plus every key of app/explanations.py TEXT; 'none' is the summary's word for a
// run without a decision.

const DECISION: Table = {
  // Filed by itself.
  filed: 'שויך לתיק לבד',
  none: 'לא נרשמה החלטה',
  // Not read, or not to be filed by rule.
  unrecognised: 'לא זיהינו איזה מסמך זה',
  whatsapp_restricted: 'הגיע בוואטסאפ, ולכן מחכה לאישור במשרד',
  sender_not_authorised: 'השולח לא רשום כאיש קשר של הלקוח',
  model_owner: 'רק הקריאה הנוספת מצאה של מי המסמך',
  model_kind: 'רק הקריאה הנוספת זיהתה איזה מסמך זה',
  model_disagrees: 'הקריאה הנוספת לא הסכימה עם הקריאה בשרת',
  processing_failed: 'העיבוד נכשל',
  retries_exhausted: 'העיבוד נכשל כמה פעמים ברצף',
  // The judge held a filing (TIK_JUDGE_ENFORCE=yes).
  judge_check_digit: 'מספר הזהות במסמך לא עובר את ספרת הביקורת',
  judge_owner: 'לא ברור של מי המסמך',
  judge_year: 'שנת המס במסמך לא סבירה',
  judge_kind: 'לא ברור מספיק איזה מסמך זה',
  judge_pages: 'חלק מהעמודים לא נקראו',
  judge_page_count: 'מספר העמודים לא תואם למסמך',
  judge_second_person: 'במסמך של אדם אחד מופיעה ת״ז של לקוח נוסף',
  judge_duplicate: 'קובץ זהה כבר התקבל',
  judge_issuer: 'המנפיק במסמך שונה מהמנפיק בשורה ברשימה',
  judge_owner_context: 'מספר הלקוח מופיע במסמך, אבל לא כמי שהמסמך הונפק לו',
  reader_unavailable: 'הקריאה הנוספת לא הייתה זמינה, ולכן צריך לבדוק',
  // Whose, which year.
  owner_unknown: 'לא מצאנו ת״ז של לקוח מהרשימה',
  several_candidates: 'המסמך מתאים ליותר מלקוח אחד',
  only_hints: 'אין ת״ז במסמך, רק רמזים של מי הוא',
  weak_hint: 'יש רק רמז אחד של מי המסמך',
  year_unknown: 'לא מצאנו את שנת המס',
  several_years: 'במסמך מופיעות כמה שנות מס',
  identity_conflict: 'במסמך ת״ז של אדם אחר',
  // Which line.
  not_on_list: 'המסמך לא ברשימת החומרים של הלקוח',
  no_case: 'אין עדיין תיק ללקוח לשנה הזו',
  case_closed: 'התיק לשנה הזו סגור',
  several_lines: 'כמה שורות ברשימה מתאימות',
  other_issuer: 'ברשימה יש מסמך כזה ממקום אחר',
  slot_taken: 'כבר התקבל מסמך לשורה הזו',
  line_free: 'השורה ברשימה התפנתה',
  line_changed: 'השורה ברשימה השתנתה בזמן הקריאה',
  bad_source_reference: 'הקריאה הפנתה לעמוד שלא קיים',
  // Pages.
  pages_missing: 'ייתכן שחסר עמוד',
  pages_extra: 'ייתכן שצורף עמוד של מסמך אחר',
  pages_unreadable: 'חלק מהעמודים לא נקראו',
  // Staff actions.
  unassigned: 'השיוך בוטל',
  restored: 'הוחזר לטיפול',
  dismissed: 'סומן כלא רלוונטי',
  reopened: 'האישור נפתח מחדש',
};
export const decisionText = from(DECISION, 'סיבה אחרת');
export const decisionKnown = known(DECISION);
/** The one code that means the document was filed without a person: not a reason to wait. */
export const FILED_CODES = new Set(['filed']);
/** Codes of a failed run: shown under "what failed", not under "why documents waited". */
export const FAILED_CODES = new Set(['processing_failed', 'retries_exhausted']);

// ---------- where processing failed ----------
// Backend: app/pipeline.py RUN_STAGES.

const STAGE: Table = {
  start: 'בתחילת העיבוד',
  read_original: 'בפתיחת הקובץ שנשמר',
  analyze: 'בקריאת המסמך בשרת',
  checks: 'בבדיקות לפני שיוך',
  route: 'בהחלטה אם לשלוח לקריאה נוספת',
  reader: 'בקריאה הנוספת (Claude)',
  apply: 'בשיוך לתיק',
  record: 'ברישום התוצאה',
  retries: 'אחרי כמה ניסיונות שנקטעו',
};
// Error types are Python exception names, an open set: a few have a sentence, the rest show
// only where it failed. The raw name never reaches the screen.
const ERROR_TYPE: Table = {
  RetriesExhausted: 'העיבוד נקטע שוב ושוב',
  TimeoutError: 'לקח יותר מדי זמן',
  MemoryError: 'הקובץ גדול מדי לעיבוד',
  FileNotFoundError: 'הקובץ השמור לא נמצא',
  PermissionError: 'אין הרשאה לקרוא את הקובץ השמור',
  OperationalError: 'תקלה זמנית במסד הנתונים',
  IntegrityError: 'התנגשות ברישום (פעולה אחרת באותו זמן)',
};
/** `נכשל בקריאת המסמך בשרת · לקח יותר מדי זמן`. The raw exception name never shows. */
export function errorText(stage: string, type: string): string {
  const where = Object.prototype.hasOwnProperty.call(STAGE, stage) ? `נכשל ${STAGE[stage]}` : 'נכשל בשלב אחר של העיבוד';
  const why = Object.prototype.hasOwnProperty.call(ERROR_TYPE, type) ? ERROR_TYPE[type] : '';
  return why ? `${where} · ${why}` : where;
}

// ---------- the external reader ----------
// Backend: app/claude_reader.py ERROR_CODES plus app/pipeline.py READER_OUTCOMES_OWN.

const READER: Table = {
  ok: 'ענה',
  error: 'תקלה לא צפויה',
  merge_failed: 'ענה, אבל לא הצלחנו להשתמש בתשובה',
  paused: 'לא נשאל: הקריאה הנוספת מושהית',
  auth: 'בעיה במפתח הגישה',
  permission: 'בעיה בהרשאות השירות',
  billing: 'נגמרה יתרת השימוש',
  rate_limited: 'עומס בקשות, לא ענה',
  overloaded: 'השירות היה עמוס',
  server: 'תקלה בצד השירות',
  too_large: 'הקובץ גדול מדי לשירות',
  rejected: 'השירות דחה את הבקשה',
  redirect: 'השירות ענה בהפניה, ולא המשכנו',
  timeout: 'לא ענה בזמן',
  network: 'לא הייתה תקשורת',
  refused: 'סירב לקרוא את המסמך',
  truncated: 'התשובה נקטעה',
  invalid_reply: 'ענה תשובה לא תקינה',
  skipped_size: 'לא נשלח: הקובץ גדול מדי',
  skipped_pages: 'לא נשלח: יותר מדי עמודים',
  skipped_type: 'לא נשלח: סוג קובץ שלא שולחים',
  skipped_encrypted: 'לא נשלח: הקובץ נעול בסיסמה',
};
export const readerText = from(READER, 'תוצאה אחרת');
export const readerKnown = known(READER);

// ---------- why a document was or was not sent to the reader ----------
// Backend: app/routing.py ROUTE_REASONS.

const ROUTE: Table = {
  external_not_configured: 'הקריאה הנוספת כבויה',
  channel_not_allowed: 'לא שולחים מסמכים שהגיעו בדרך הזו',
  whatsapp_restricted: 'לא שולחים מסמכים רגישים מוואטסאפ',
  identity_document: 'לא שולחים צילומי תעודת זהות',
  unclassified_not_allowed: 'לא שולחים מסמך שלא זוהה',
  local_sufficient: 'השרת הסתדר לבד',
  allowed: 'נשלח לקריאה נוספת',
};
export const routeText = from(ROUTE, 'סיבה אחרת');

// ---------- the judge ----------
// Backend: app/judge.py CHECK_CODES. The sentence says what the check found when it failed.

const JUDGE_CHECK: Table = {
  owner_check_digit: 'מספר הזהות במסמך לא תקין (ספרת ביקורת)',
  owner_in_scope: 'לא נמצא לקוח אחד ברור שהמסמך שלו',
  year_plausible: 'שנת המס חסרה או לא סבירה',
  kind_evidence: 'לא זוהה סוג המסמך',
  pages_readable: 'חלק מהעמודים לא נקראו',
  page_count: 'מספר העמודים לא תואם למסמך',
  second_person: 'במסמך ת״ז של לקוח נוסף',
  duplicate_hash: 'קובץ זהה כבר התקבל',
  issuer_line: 'המנפיק לא מתאים לשורה ברשימה',
  owner_context: 'מספר הלקוח מופיע רק כמעסיק או כתיק ניכויים',
  reader_available: 'הקריאה הנוספת לא הגיעה (תקלה, השהיה או תשובה לא תקינה)',
  reader_agrees: 'הקריאה הנוספת לא הסכימה עם הקריאה בשרת',
};
export const judgeCheckText = from(JUDGE_CHECK, 'בדיקה אחרת');

const VERDICT: Table = {
  pass: 'הבדיקה לא עצרה',
  hold: 'הבדיקה עצרה לבדיקה במשרד',
};
export const verdictText = from(VERDICT, '');

// ---------- what staff corrected ----------
// Backend: app/corrections.py CATEGORIES.

const CORRECTION: Table = {
  none: 'לא היה צריך לתקן',
  wrong_kind: 'סוג המסמך זוהה לא נכון',
  wrong_year: 'שנת המס זוהתה לא נכון',
  wrong_owner: 'שויך ללקוח הלא נכון',
  wrong_line: 'שויך לשורה הלא נכונה ברשימה',
  missed: 'המערכת לא הציעה כלום',
  should_not_file: 'שויך לבד, והצוות הוציא אותו',
  other: 'תיקון אחר',
};
export const correctionText = from(CORRECTION, 'תיקון אחר');

// ---------- importer: why a row is skipped ----------
// Backend: app/importer.py REJECT_CODES.

const IMPORT_REJECT: Table = {
  missing_id: 'חסר מספר זהות',
  invalid_id: 'מספר זהות לא תקין (גם אחרי השלמת אפסים)',
  invalid_check_digit: 'מספר הזהות לא עובר את בדיקת ספרת הביקורת. כנראה יש בו טעות הקלדה',
  missing_name: 'חסר שם',
  formula: 'בתא יש נוסחה במקום ערך',
  name_too_long: 'השם ארוך מדי',
  duplicate_id: 'אותו מספר זהות מופיע ביותר משורה אחת בקובץ',
  invalid_partner_id: 'מספר הזהות של בן/בת הזוג לא תקין',
  partner_clash: 'מספר זהות שכבר רשום אצל אדם אחר (לקוח או בן/בת זוג)',
  partner_has_lines: 'בקובץ בן/בת זוג אחר, אבל לבן/בת הזוג הנוכחי יש שורות בתיק; הלקוח לא ישתנה',
};
export const importRejectText = from(IMPORT_REJECT, 'השורה לא נקראה כמו שצריך');

// ---------- importer: rows imported, but worth a look ----------
// Backend: app/importer.py WARNING_CODES.

const IMPORT_WARNING: Table = {
  check_digit_unverified: 'מספר הזהות לא עובר את בדיקת ספרת הביקורת. בסביבת הבדיקה השורה תיובא בכל זאת',
};
export const importWarningText = from(IMPORT_WARNING, 'כדאי לבדוק את השורה הזו');

// ---------- channels ----------

const CHANNEL: Table = { ...CHANNEL_LABEL, manual: 'הוסף במשרד', office: 'הוסף במשרד', test: 'כלי בדיקה' };
export const channelText = from(CHANNEL, 'דרך אחרת');
