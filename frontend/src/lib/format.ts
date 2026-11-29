// Hebrew dates, numbers and counted nouns.

const MONTHS = ['בינואר', 'בפברואר', 'במרץ', 'באפריל', 'במאי', 'ביוני', 'ביולי', 'באוגוסט', 'בספטמבר', 'באוקטובר', 'בנובמבר', 'בדצמבר'];

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function clock(date: Date): string {
  const hours = String(date.getHours()).padStart(2, '0');
  const minutes = String(date.getMinutes()).padStart(2, '0');
  return `${hours}:${minutes}`;
}

/** `היום 10:42`, `אתמול 09:15`, `12 בנובמבר`, `3 במרץ 2024`. Input is Unix seconds. */
export function formatWhen(seconds: number | null | undefined, now: Date = new Date()): string {
  if (!seconds) return '';
  const date = new Date(seconds * 1000);
  if (sameDay(date, now)) return `היום ${clock(date)}`;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (sameDay(date, yesterday)) return `אתמול ${clock(date)}`;
  const day = `${date.getDate()} ${MONTHS[date.getMonth()]}`;
  return date.getFullYear() === now.getFullYear() ? day : `${day} ${date.getFullYear()}`;
}

/** Full date and time for a tooltip or a history line. */
export function formatFull(seconds: number): string {
  const date = new Date(seconds * 1000);
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}, ${clock(date)}`;
}

export function formatShekels(agorot: number): string {
  return '₪' + Math.round(agorot / 100).toLocaleString('he-IL');
}

/** `מסמך אחד`, `2 מסמכים`. */
export function countOf(n: number, one: string, many: string): string {
  return n === 1 ? one : `${n} ${many}`;
}

export function documentsCount(n: number): string {
  return countOf(n, 'מסמך אחד', 'מסמכים');
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function newId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return 'id-' + Date.now().toString(36) + Math.random().toString(36).slice(2);
}

export const CURRENT_TAX_YEAR = 2025;

export function yearChoices(): number[] {
  const thisYear = new Date().getFullYear();
  const years: number[] = [];
  for (let year = thisYear; year >= thisYear - 4; year--) years.push(year);
  return years;
}

/** `972500000001` or `0500000001` → `050-000-0001`. Anything else is returned as given. */
export function formatPhone(raw: string): string {
  const digits = (raw || '').replace(/\D/g, '');
  const local = digits.startsWith('972') ? '0' + digits.slice(3) : digits;
  if (/^05\d{8}$/.test(local)) return `${local.slice(0, 3)}-${local.slice(3, 6)}-${local.slice(6)}`;
  if (/^0[2-9]\d{7}$/.test(local)) return `${local.slice(0, 2)}-${local.slice(2, 5)}-${local.slice(5)}`;
  return raw;
}
