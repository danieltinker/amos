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

// ---------- why a document waited for a person (decision / explanation codes) ----------

const DECISION: Table = {
  // Filed by itself.
  filed: 'שויך לתיק לבד',
  auto_filed: 'שויך לתיק לבד',
  received: 'שויך לתיק לבד',
  // Not read, or not to be filed by rule.
  unrecognised: 'לא זיהינו איזה מסמך זה',
  whatsapp_restricted: 'הגיע בוואטסאפ, ולכן מחכה לאישור במשרד',
  sender_not_authorised: 'השולח לא רשום כאיש קשר של הלקוח',
  model_owner: 'רק הקריאה הנוספת מצאה של מי המסמך',
  model_kind: 'רק הקריאה הנוספת זיהתה איזה מסמך זה',
  model_disagrees: 'הקריאה הנוספת לא הסכימה עם הקריאה בשרת',
  processing_failed: 'העיבוד נכשל',
  retries_exhausted: 'העיבוד נכשל כמה פעמים ברצף',
  // Whose, which year.
  owner_unknown: 'לא מצאנו ת״ז של לקוח מהרשימה',
  several_candidates: 'המסמך מתאים ליותר מלקוח אחד',
  only_hints: 'אין ת״ז במסמך, רק רמזים של מי הוא',
  weak_hint: 'יש רק רמז אחד של מי המסמך',
  year_unknown: 'לא מצאנו את שנת המס',
  identity_conflict: 'במסמך ת״ז של אדם אחר',
  identity_mismatch: 'במסמך ת״ז של אדם אחר',
  // Which line.
  not_on_list: 'המסמך לא ברשימת החומרים של הלקוח',
  no_case: 'אין עדיין תיק ללקוח לשנה הזו',
  case_closed: 'התיק לשנה הזו סגור',
  several_lines: 'כמה שורות ברשימה מתאימות',
  other_issuer: 'ברשימה יש מסמך כזה ממקום אחר',
  slot_taken: 'כבר התקבל מסמך לשורה הזו',
  line_changed: 'השורה ברשימה השתנתה בזמן הקריאה',
  bad_source_reference: 'הקריאה הפנתה לעמוד שלא קיים',
  // Pages.
  pages_missing: 'ייתכן שחסר עמוד',
  pages_extra: 'ייתכן שצורף עמוד של מסמך אחר',
  pages_unreadable: 'חלק מהעמודים לא נקראו',
  // The judge (spec §3) when it held a filing.
  judge_hold: 'הבדיקה לפני שיוך עצרה את המסמך',
  judge_held: 'הבדיקה לפני שיוך עצרה את המסמך',
  id_check_digit: 'מספר הזהות במסמך לא תקין',
  owner_out_of_scope: 'בעל המסמך לא ברשימת הלקוחות',
  year_out_of_range: 'שנת המס במסמך לא סבירה',
  kind_evidence_weak: 'אין מספיק סימנים לסוג המסמך',
  issuer_mismatch: 'המנפיק לא מתאים לשורה ברשימה',
  low_text_quality: 'הסריקה לא ברורה מספיק',
  second_person: 'במסמך מופיעה ת״ז של אדם נוסף',
  duplicate: 'המסמך כבר התקבל קודם',
  // Staff actions.
  unassigned: 'השיוך בוטל',
  restored: 'הוחזר לטיפול',
  dismissed: 'סומן כלא רלוונטי',
  reopened: 'האישור נפתח מחדש',
};
export const decisionText = from(DECISION, 'סיבה אחרת');
export const decisionKnown = known(DECISION);
/** Codes that mean the document was filed without a person: not a reason to wait. */
export const FILED_CODES = new Set(['filed', 'auto_filed', 'received']);

// ---------- where processing failed ----------

const STAGE: Table = {
  intake: 'בקבלת הקובץ',
  upload: 'בקבלת הקובץ',
  storage: 'בשמירת הקובץ',
  scan: 'בבדיקת הווירוסים',
  malware: 'בבדיקת הווירוסים',
  convert: 'בהכנת הקובץ לקריאה',
  preview: 'בהכנת הקובץ לקריאה',
  analysis: 'בקריאת המסמך בשרת',
  local: 'בקריאת המסמך בשרת',
  ocr: 'בזיהוי הטקסט בסריקה',
  route: 'בהחלטה אם לשלוח לקריאה נוספת',
  reader: 'בקריאה הנוספת (Claude)',
  external: 'בקריאה הנוספת (Claude)',
  judge: 'בבדיקה לפני שיוך',
  filing: 'בשיוך לתיק',
  apply: 'בשיוך לתיק',
  worker: 'בתור העיבוד',
};
const ERROR_TYPE: Table = {
  timeout: 'לקח יותר מדי זמן',
  Timeout: 'לקח יותר מדי זמן',
  TimeoutError: 'לקח יותר מדי זמן',
  MemoryError: 'הקובץ גדול מדי לעיבוד',
  too_large: 'הקובץ גדול מדי לעיבוד',
  encrypted: 'הקובץ נעול בסיסמה',
  corrupt: 'הקובץ פגום',
  unsupported: 'סוג קובץ שהמערכת לא קוראת',
};
/** `נכשל בקריאת המסמך בשרת · לקח יותר מדי זמן`. The raw exception name never shows. */
export function errorText(stage: string, type: string): string {
  const where = Object.prototype.hasOwnProperty.call(STAGE, stage) ? `נכשל ${STAGE[stage]}` : 'נכשל בשלב אחר של העיבוד';
  const why = Object.prototype.hasOwnProperty.call(ERROR_TYPE, type) ? ERROR_TYPE[type] : '';
  return why ? `${where} · ${why}` : where;
}

// ---------- the external reader ----------

const READER: Table = {
  ok: 'ענה כרגיל',
  agreed: 'ענה, והסכים עם הקריאה בשרת',
  confirmed: 'ענה, והסכים עם הקריאה בשרת',
  disagreed: 'ענה, ולא הסכים עם הקריאה בשרת',
  local_sufficient: 'לא נשאל: השרת הסתדר לבד',
  not_called: 'לא נשאל',
  none: 'לא נשאל',
  paused: 'לא נשאל: הקריאה הנוספת מושהית',
  timeout: 'לא ענה בזמן',
  network: 'לא הייתה תקשורת',
  rate_limited: 'עומס בקשות, לא ענה',
  overloaded: 'השירות היה עמוס',
  server: 'תקלה בצד השירות',
  auth: 'בעיה במפתח הגישה',
  permission: 'בעיה בהרשאות השירות',
  billing: 'נגמרה יתרת השימוש',
  refused: 'סירב לקרוא את המסמך',
  refusal: 'סירב לקרוא את המסמך',
  invalid_reply: 'ענה תשובה לא תקינה',
  truncated: 'התשובה נקטעה',
  too_large: 'הקובץ גדול מדי לשליחה',
  skipped_size: 'לא נשלח: הקובץ גדול מדי',
  skipped_type: 'לא נשלח: סוג קובץ שלא שולחים',
  skipped_pages: 'לא נשלח: יותר מדי עמודים',
  skipped_encrypted: 'לא נשלח: הקובץ נעול בסיסמה',
  merge_failed: 'ענה, אבל לא הצלחנו להשתמש בתשובה',
  error: 'תקלה לא צפויה',
};
export const readerText = from(READER, 'תוצאה אחרת');
export const readerKnown = known(READER);

// ---------- why a document was or was not sent to the reader ----------

const ROUTE: Table = {
  allowed: 'נשלח לקריאה נוספת',
  local_sufficient: 'השרת הסתדר לבד',
  external_not_configured: 'הקריאה הנוספת כבויה',
  channel_not_allowed: 'לא שולחים מסמכים שהגיעו בדרך הזו',
  whatsapp_restricted: 'לא שולחים מסמכים רגישים מוואטסאפ',
  identity_document: 'לא שולחים צילומי תעודת זהות',
  unclassified_not_allowed: 'לא שולחים מסמך שלא זוהה',
  fixture: 'מסמך דוגמה',
};
export const routeText = from(ROUTE, 'סיבה אחרת');

// ---------- the judge ----------

const JUDGE_CHECK: Table = {
  id_check_digit: 'מספר הזהות במסמך לא תקין (ספרת ביקורת)',
  owner_check_digit: 'מספר הזהות במסמך לא תקין (ספרת ביקורת)',
  owner_in_scope: 'בעל המסמך לא ברשימת הלקוחות',
  owner_client: 'בעל המסמך לא ברשימת הלקוחות',
  year_present: 'לא נמצאה שנת מס',
  year_plausible: 'שנת המס לא סבירה',
  year_range: 'שנת המס לא סבירה',
  kind_evidence: 'אין מספיק סימנים לסוג המסמך',
  issuer_line: 'המנפיק לא מתאים לשורה ברשימה',
  issuer_consistent: 'המנפיק לא מתאים לשורה ברשימה',
  pages: 'מספר העמודים לא מתאים',
  page_count: 'מספר העמודים לא מתאים',
  text_quality: 'הסריקה לא ברורה מספיק',
  quality: 'הסריקה לא ברורה מספיק',
  second_person: 'במסמך ת״ז של אדם נוסף',
  second_person_id: 'במסמך ת״ז של אדם נוסף',
  duplicate: 'המסמך כבר התקבל קודם',
  duplicate_hash: 'המסמך כבר התקבל קודם',
  model_agrees: 'הקריאה הנוספת לא הסכימה עם הקריאה בשרת',
  model_kind: 'הקריאה הנוספת זיהתה סוג מסמך אחר',
  model_year: 'הקריאה הנוספת מצאה שנה אחרת',
  model_owner: 'הקריאה הנוספת מצאה בעלים אחר',
};
export const judgeCheckText = from(JUDGE_CHECK, 'בדיקה אחרת');

const VERDICT: Table = { pass: 'עבר את הבדיקה', hold: 'נעצר לבדיקה במשרד' };
export const verdictText = from(VERDICT, '');

// ---------- what staff corrected ----------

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

const IMPORT_REJECT: Table = {
  invalid_id: 'מספר זהות לא תקין',
  id_invalid: 'מספר זהות לא תקין',
  bad_id: 'מספר זהות לא תקין',
  check_digit: 'מספר הזהות לא עובר את ספרת הביקורת',
  bad_check_digit: 'מספר הזהות לא עובר את ספרת הביקורת',
  id_check_digit: 'מספר הזהות לא עובר את ספרת הביקורת',
  missing_id: 'חסר מספר זהות',
  id_missing: 'חסר מספר זהות',
  missing_identifier: 'חסר מספר זהות',
  missing_name: 'חסר שם',
  name_missing: 'חסר שם',
  duplicate: 'הלקוח כבר מופיע בשורה קודמת בקובץ',
  duplicate_id: 'הלקוח כבר מופיע בשורה קודמת בקובץ',
  duplicate_identifier: 'הלקוח כבר מופיע בשורה קודמת בקובץ',
  formula: 'בתא יש נוסחה במקום ערך',
  formula_like: 'בתא יש נוסחה במקום ערך',
  too_long: 'אחד הערכים ארוך מדי',
  bad_phone: 'מספר הטלפון לא תקין',
  invalid_phone: 'מספר הטלפון לא תקין',
  bad_email: 'כתובת המייל לא תקינה',
  invalid_email: 'כתובת המייל לא תקינה',
};
export const importRejectText = from(IMPORT_REJECT, 'השורה לא נקראה כמו שצריך');

// ---------- channels ----------

const CHANNEL: Table = { ...CHANNEL_LABEL, manual: 'הוסף במשרד', office: 'הוסף במשרד', test: 'כלי בדיקה' };
export const channelText = from(CHANNEL, 'דרך אחרת');
