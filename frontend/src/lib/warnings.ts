// Analyzer warnings in plain Hebrew. The engine writes short English notes; known ones are
// translated here, Hebrew ones pass through, and anything else is left out of the screen.
import type { Catalog } from '../types';

type Rule = [RegExp, (match: RegExpMatchArray, labels: Catalog) => string | null];

const label = (labels: Catalog, kind: string) => labels[kind] ?? 'סוג אחר';

const RULES: Rule[] = [
  [/^document says (\d+) pages; file has (\d+)/, m => `במסמך כתוב שיש בו ${m[1]} עמודים, אבל בקובץ יש ${m[2]}. אולי חסר עמוד.`],
  [/^ambiguous kind: (\S+) [\d.]+ vs (\S+)/, (m, l) => `לא ברור אם זה ${label(l, m[1])} או ${label(l, m[2])}.`],
  [/^also resembles (\S+)/, (m, l) => `המסמך דומה גם ל${label(l, m[1])}.`],
  [/^other tax year also stated: (\d+)/, m => `במסמך מופיעה גם שנת ${m[1]}.`],
  [/^page markers disagree/, () => 'מספרי העמודים במסמך לא עקביים.'],
  [/^no readable text/, () => 'לא הצלחנו לקרוא טקסט מהמסמך.'],
  [/^text layer of page (\d+) could not be read/, m => `לא הצלחנו לקרוא את עמוד ${m[1]}.`],
  [/^page (\d+) could not be rendered/, m => `לא הצלחנו להציג את עמוד ${m[1]}.`],
  [/^OCR limit reached; pages not read: (.+)$/, m => `עמודים שלא נקראו: ${m[1]}.`],
  [/^document has (\d+) pages; only the first (\d+) were read/, m => `נקראו רק ${m[2]} העמודים הראשונים מתוך ${m[1]}.`],
  [/^empty file/, () => 'הקובץ ריק.'],
  [/analysis failed|engine is not installed/, () => 'לא הצלחנו לקרוא את המסמך. אפשר לשייך אותו ידנית.'],
  [/^declared type/, () => 'סוג הקובץ לא תואם את התוכן שלו.'],
  [/^external .*(disagrees|failed)/, () => 'קריאה נוספת לא הסתדרה עם הקריאה בשרת. נשארה הקריאה מהשרת.'],
];

const HEBREW = /[֐-׿]/;

export function readableWarnings(raw: (string | undefined)[], labels: Catalog): string[] {
  const out: string[] = [];
  for (const text of raw) {
    if (!text) continue;
    let result: string | null = HEBREW.test(text) ? text : null;
    for (const [pattern, render] of RULES) {
      const match = text.match(pattern);
      if (match) {
        result = render(match, labels);
        break;
      }
    }
    if (result && !out.includes(result)) out.push(result);
  }
  return out;
}
