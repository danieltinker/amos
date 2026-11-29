"""Weighted phrase rules that classify a document into a catalog kind (spec §4).

How scoring works
- Text is normalised with `types.normalize` (lower case, no niqqud, unified quotes and dashes).
- Rules are tried longest pattern first. A match masks its characters, so a shorter phrase inside a
  longer one is not counted twice ("חשבונית מס קבלה" is not also a "קבלה").
- Each rule counts at most once per document, at its best weight. A match in the top lines of a page
  (where form titles sit) counts in full; a match further down counts TOP_FACTOR less.
- Rules with weight 0 only mask: a label such as "מספר זהות" appears on nearly every form and must
  not be read as evidence of an identity card.
- `kind` is set when the best kind reaches THRESHOLD and no second kind is close to it.

Weights: about 1.0 is a form title on its own; 0.3-0.6 a phrase typical of the kind but shared with
others; 0.1-0.2 a weak hint such as a bare form number. Phrases are drafts based on public
descriptions of each document (gov.il, btl.gov.il, bank and fund pages) and general office
knowledge. They must be validated against authorised real samples before they are relied on.
"""
from dataclasses import dataclass
import re

from .types import normalize

THRESHOLD = 0.9
AMBIGUITY_RATIO = 0.75
TOP_LINES = 8
TOP_FACTOR = 0.7
FULL_CONFIDENCE = 1.5

_HEB = 'א-ת'
_PREFIX = '(?:[ובהלמשכ]{0,2})'   # attached Hebrew prefixes: ו ה ב ל מ ש כ
_BARE_NUMBER_BEFORE = r'(?<![\d])(?<![\d][.,/\-])'
_BARE_NUMBER_AFTER = r'(?![\d])(?![.,/\-]\d)'


def phrase(text: str) -> str:
    """Regex for a normalised phrase: optional quotes, flexible spacing, Hebrew word edges."""
    parts = []
    for char in text:
        if char == ' ':
            parts.append(r'\s*')
        elif char == '"':
            parts.append('["\']?')
        elif char == '.':
            parts.append(r'[.\s]?')
        elif char == '/':
            parts.append(r'[\s/\-]*')
        else:
            parts.append(re.escape(char))
    body = ''.join(parts)
    starts_hebrew = bool(re.match(f'[{_HEB}]', text))
    ends_hebrew = bool(re.search(f'[{_HEB}]$', text))
    start = f'(?<![{_HEB}]){_PREFIX}' if starts_hebrew else r'(?<![\w])'
    end = f'(?![{_HEB}])' if ends_hebrew else r'(?![\w])'
    return start + body + end


def form_number(number: str) -> str:
    """A bare form number as its own token, not part of an amount, date or phone number."""
    return _BARE_NUMBER_BEFORE + re.escape(number) + _BARE_NUMBER_AFTER


def form_title(number: str) -> str:
    """'טופס 106', 'טופס מס' 106', 'אישור 867'."""
    return (f'(?<![{_HEB}]){_PREFIX}(?:טופס|אישור|טפסי)\\s*(?:מס[\'"]?|מספר)?\\s*'
            + re.escape(number) + _BARE_NUMBER_AFTER)


def synthetic_type(kind: str) -> str:
    """The English synthetic fixture line 'Document type: 106'."""
    return r'document\s*type\s*:\s*' + re.escape(kind.lower()) + r'(?![\w])'


@dataclass(frozen=True)
class Rule:
    kind: str | None      # None: a masking-only rule
    pattern: str          # regex over normalised text
    weight: float
    label: str            # shown in kind_evidence
    basis: str            # what the rule is based on


def P(kind, text, weight, basis):
    return Rule(kind, phrase(text), weight, text, basis)


def R(kind, pattern, weight, label, basis):
    return Rule(kind, pattern, weight, label, basis)


SYNTHETIC_KINDS = ('106', '867', '857', 'provident', 'pension', 'unemployment', 'reserve_duty',
                   'maternity', 'retirement', 'nii_exempt', 'rent_income', 'life_insurance',
                   'disabled_child', 'id', 'vehicle_license', 'mandatory_insurance',
                   'comprehensive_insurance', 'arnona', 'business_insurance', 'receipt',
                   'tax_invoice', 'pnl')

RULES: list[Rule] = [
    # ---- synthetic English fixtures (scripts/generate_fixtures.py writes "Document type: <id>")
    *[R(kind, synthetic_type(kind), 2.0, f'Document type: {kind}', 'synthetic fixture format')
      for kind in SYNTHETIC_KINDS],

    # ---- labels common to many forms: mask only, never evidence of a kind
    P(None, 'מספר תעודת זהות', 0, 'ID label printed on most forms'),
    P(None, 'מס תעודת זהות', 0, 'ID label printed on most forms'),
    P(None, 'מס\' תעודת זהות', 0, 'ID label printed on most forms'),
    P(None, 'מספר זהות', 0, 'ID label printed on most forms'),
    P(None, 'אישור שנתי למס הכנסה', 0, 'generic title used by funds and by Bituach Leumi alike'),
    P(None, 'מסמך סינתטי לבדיקה', 0, 'banner of the synthetic Hebrew fixtures'),

    # ---- 106: annual salary and tax certificate an employer gives each employee
    R('106', form_title('106'), 1.2, 'טופס 106', 'form title; gov.il service "אישור על משכורת וניכוי מס - טופס 106"'),
    P('106', 'אישור על משכורת וניכוי מס', 1.0, 'official gov.il name of form 106'),
    P('106', 'ריכוז נתוני שכר', 0.5, 'common heading of payroll-system 106 printouts'),
    P('106', 'ריכוז שנתי', 0.3, 'annual payroll summary wording on 106 printouts'),
    P('106', 'שם המעסיק', 0.4, 'employer name label on 106'),
    P('106', 'תיק ניכויים', 0.25, 'employer deductions file; also on 857/806'),
    P('106', 'הכנסה ממשכורת', 0.3, 'salary income wording'),
    R('106', form_number('106'), 0.15, '106', 'bare form number: a weak hint only'),

    # ---- pension: annual certificate on pension / annuity payments (pension payers issue a 106 too)
    R('pension', f'(?<![{_HEB}]){_PREFIX}טופס\\s*106\\s*(?:ל|של\\s*)?(?:פנסיונר|גמלאי|מקבלי?\\s*(?:ה)?קצבה)',
      2.0, 'טופס 106 לפנסיונר', 'pension payers issue a 106 to pensioners; title names the pensioner'),
    P('pension', 'אישור שנתי על קצבה', 1.2, 'catalog wording for the annual annuity certificate'),
    P('pension', 'אישור על תשלום קצבה', 1.0, 'annuity payment certificate wording'),
    P('pension', 'מקבל הקצבה', 0.6, 'annuitant label'),
    P('pension', 'מקבלי קצבה', 0.6, 'annuitant label'),
    P('pension', 'פנסיונר', 0.5, 'pensioner'),
    P('pension', 'קצבה חודשית', 0.4, 'monthly annuity amount'),
    P('pension', 'קצבת פרישה', 0.5, 'retirement annuity'),
    P('pension', 'תלוש קצבה', 0.8, 'annuity payslip'),

    # ---- Bituach Leumi benefits (btl.gov.il certificate names)
    P('unemployment', 'אישור שנתי למס הכנסה - אבטלה', 1.6, 'btl.gov.il: "אישור שנתי למס הכנסה - אבטלה"'),
    P('unemployment', 'דמי אבטלה', 1.0, 'name of the unemployment benefit'),
    P('unemployment', 'אבטלה', 0.5, 'unemployment'),
    P('reserve_duty', 'אישור על תשלום תגמולי מילואים', 1.6, 'btl.gov.il reserve-duty certificate name'),
    P('reserve_duty', 'תגמולי מילואים', 1.0, 'name of the reserve-duty compensation'),
    P('reserve_duty', 'שירות מילואים', 0.6, 'reserve service'),
    P('reserve_duty', 'מילואים', 0.4, 'reserve duty'),
    P('maternity', 'דמי לידה', 1.0, 'name of the maternity benefit (btl annual certificate)'),
    P('maternity', 'חופשת לידה', 0.5, 'maternity leave'),
    P('maternity', 'מענק לידה', 0.4, 'birth grant, usually paid with maternity benefit'),
    P(None, 'המוסד לביטוח לאומי', 0, 'issuer of many kinds; not evidence of one'),

    # ---- nii_exempt: Bituach Leumi allowances that are exempt from income tax (draft list)
    P('nii_exempt', 'קצבת נכות כללית', 1.2, 'general disability allowance (btl certificate wording)'),
    P('nii_exempt', 'קצבת נכות', 0.8, 'disability allowance'),
    P('nii_exempt', 'נכות כללית', 0.8, 'general disability allowance (btl)'),
    P('nii_exempt', 'גמלת סיעוד', 0.8, 'long-term care allowance (btl)'),
    P('nii_exempt', 'גמלת ניידות', 0.8, 'mobility allowance (btl)'),
    P('nii_exempt', 'קצבת ילדים', 0.8, 'child allowance (btl)'),
    P('nii_exempt', 'גמלת שאירים', 0.6, 'survivors allowance (btl); tax status needs accountant review'),

    # ---- disabled_child: documents for the disabled-child credit
    P('disabled_child', 'ילד נטול יכולת', 1.2, 'income-tax term for the disabled-child credit'),
    P('disabled_child', 'נטול יכולת', 0.9, 'short form of the term'),
    P('disabled_child', 'גמלת ילד נכה', 1.2, 'btl disabled-child allowance'),
    P('disabled_child', 'ילד נכה', 0.9, 'disabled child'),

    # ---- retirement: severance and retirement grants
    R('retirement', form_title('161') + '|' + form_title('161א') + '|' + form_title('161ד'), 1.2,
      'טופס 161', 'form 161 (notice of retirement), 161א, 161ד (fixation of rights)'),
    P('retirement', 'הודעה על פרישה', 0.8, 'title of form 161'),
    P('retirement', 'פרישה מעבודה', 0.8, 'catalog wording'),
    P('retirement', 'מענק פרישה', 0.8, 'retirement grant'),
    P('retirement', 'מענקי פרישה', 0.8, 'retirement grants'),
    P('retirement', 'פיצויי פיטורים', 0.6, 'severance pay'),
    P('retirement', 'קיבוע זכויות', 0.6, 'fixation of rights (161ד)'),

    # ---- 857 / 806: annual certificate of tax withheld at source from payments
    R('857', form_title('857'), 1.2, 'טופס 857', 'form title'),
    P('857', 'ניכוי מס הכנסה מתשלומים', 0.8, 'title wording "אישור שנתי על ניכוי מס הכנסה מתשלומים..."'),
    P('857', 'מתשלומים המחייבים ניכוי מס במקור', 0.8, 'same title wording'),
    R('857', form_title('806'), 0.8, 'טופס 806', 'gov.il 806 carries the 857 title; accountant to confirm filing it as 857'),
    R('857', form_number('857'), 0.15, '857', 'bare form number'),

    # ---- 867: bank / broker certificate on interest, dividend and capital gains
    R('867', form_title('867'), 1.2, 'טופס 867', 'form title used by banks ("אישור ניכוי מס במקור - טופס 867")'),
    P('867', 'רווחי הון', 0.4, 'capital gains section'),
    P('867', 'דיבידנד', 0.3, 'dividend section'),
    P('867', 'ריבית', 0.2, 'interest section'),
    P('867', 'ניירות ערך', 0.2, 'securities'),
    P('867', 'שם הבנק', 0.3, 'bank name label'),
    R('867', form_number('867'), 0.15, '867', 'bare form number'),

    # ---- rent_income
    P('rent_income', 'הכנסות משכר דירה', 1.2, 'catalog wording'),
    P('rent_income', 'הכנסה משכירות', 1.0, 'rental income'),
    P('rent_income', 'הסכם שכירות', 1.0, 'lease agreement title'),
    P('rent_income', 'חוזה שכירות', 1.0, 'lease agreement title'),
    P('rent_income', 'דמי שכירות', 0.6, 'rent'),
    P('rent_income', 'שכר דירה', 0.6, 'rent'),
    P('rent_income', 'המשכיר', 0.3, 'landlord'),
    P('rent_income', 'השוכר', 0.3, 'tenant'),

    # ---- provident: deposits to provident / study / pension savings (fund annual tax certificate)
    P('provident', 'אישור שנתי על הפקדות', 1.2, 'annual deposits certificate of a fund'),
    P('provident', 'אישור על הפקדות', 0.9, 'gov.il: "אישור על הפקדות לקופת גמל"'),
    P('provident', 'דוח שנתי לעמית', 0.8, 'annual member report of a fund'),
    P('provident', 'קופת גמל', 0.5, 'provident fund'),
    P('provident', 'קרן השתלמות', 0.5, 'study fund'),
    P('provident', 'קרן פנסיה', 0.3, 'pension savings fund'),
    P('provident', 'הפקדות', 0.4, 'deposits'),
    P('provident', 'סעיף 47', 0.4, 'deduction for self-employed deposits (Income Tax Ordinance s.47)'),
    P('provident', 'סעיף 45א', 0.3, 'credit for deposits (s.45A); also life insurance'),
    P('provident', 'עמית', 0.3, 'fund member'),
    P('provident', 'החברה המנהלת', 0.3, 'fund manager'),

    # ---- life_insurance / loss of working capacity
    P('life_insurance', 'ביטוח חיים', 1.0, 'life insurance'),
    P('life_insurance', 'אובדן כושר עבודה', 1.0, 'loss of working capacity'),
    P('life_insurance', 'אבדן כושר עבודה', 1.0, 'alternative spelling'),
    P('life_insurance', 'ביטוח ריסק', 0.8, 'term life insurance'),
    P('life_insurance', 'פרמיה', 0.3, 'premium'),
    P('life_insurance', 'פרמיות', 0.3, 'premiums'),

    # ---- identity card
    P('id', 'רשות האוכלוסין', 0.6, 'issuer of the Israeli ID card'),
    P('id', 'משרד הפנים', 0.4, 'issuer of the Israeli ID card'),
    P('id', 'תעודת זהות', 0.5, 'card title; the bare label is masked above'),
    P('id', 'שם האב', 0.4, 'ID card field'),
    P('id', 'שם האם', 0.4, 'ID card field'),
    P('id', 'מקום הלידה', 0.4, 'ID card field'),
    P('id', 'תאריך הנפקה', 0.2, 'ID card field; also on licences'),
    P('id', 'identity card', 0.6, 'English line on the card'),

    # ---- vehicle and its insurance
    P('vehicle_license', 'רישיון רכב', 1.0, 'title of the vehicle licence'),
    P('vehicle_license', 'רשיון רכב', 1.0, 'alternative spelling'),
    P('vehicle_license', 'משרד התחבורה', 0.5, 'issuer'),
    P('vehicle_license', 'תוקף הרישיון', 0.3, 'licence validity'),
    P('vehicle_license', 'שנת ייצור', 0.3, 'year of manufacture field'),
    P('mandatory_insurance', 'תעודת ביטוח חובה', 1.4, 'compulsory motor insurance certificate'),
    P('mandatory_insurance', 'ביטוח חובה', 1.0, 'compulsory motor insurance'),
    P('comprehensive_insurance', 'ביטוח מקיף', 1.0, 'comprehensive motor insurance'),
    P('comprehensive_insurance', 'ביטוח רכב מקיף', 1.2, 'comprehensive motor insurance'),
    P('comprehensive_insurance', 'צד ג', 0.3, 'third-party cover, sold with comprehensive'),

    # ---- business
    P('arnona', 'חשבון ארנונה', 1.2, 'municipal tax bill'),
    P('arnona', 'הודעת תשלום ארנונה', 1.2, 'municipal tax notice'),
    P('arnona', 'ארנונה', 1.0, 'municipal property tax'),
    P('arnona', 'שטח לחיוב', 0.3, 'billed area field'),
    P('arnona', 'מספר נכס', 0.3, 'property number field'),
    P('business_insurance', 'ביטוח בית עסק', 1.2, 'business premises insurance'),
    P('business_insurance', 'ביטוח עסק', 1.0, 'business insurance'),
    P('business_insurance', 'ביטוח לעסק', 1.0, 'business insurance'),
    P('business_insurance', 'אחריות מקצועית', 0.5, 'professional liability'),
    P('tax_invoice', 'חשבונית מס/קבלה', 1.2, 'combined tax invoice and receipt: filed as a tax invoice'),
    P('tax_invoice', 'חשבונית מס', 1.0, 'tax invoice title'),
    P('tax_invoice', 'tax invoice', 1.0, 'English title'),
    P('tax_invoice', 'לפני מע"מ', 0.4, 'net before VAT'),
    P('tax_invoice', 'מע"מ', 0.3, 'VAT line'),
    P('receipt', 'קבלה מספר', 1.0, 'receipt title with number'),
    P('receipt', 'קבלה מס\'', 1.0, 'receipt title with number'),
    P('receipt', 'קבלה', 0.6, 'receipt'),
    P('receipt', 'receipt', 0.6, 'English title'),
    P('receipt', 'התקבל מאת', 0.5, 'received-from line'),
    P('receipt', 'אמצעי תשלום', 0.3, 'payment method table'),
    P('pnl', 'דוח רווח והפסד', 1.2, 'profit and loss statement'),
    P('pnl', 'רווח והפסד', 0.9, 'profit and loss'),
    P('pnl', 'רווח גולמי', 0.3, 'gross profit line'),
]

_COMPILED = sorted(((rule, re.compile(rule.pattern)) for rule in RULES),
                   key=lambda item: -len(item[0].label))


@dataclass
class KindResult:
    kind: str | None
    score: float
    evidence: list[str]
    warnings: list[str]
    scores: dict


def _top_region_end(text: str) -> int:
    """Character offset where the first TOP_LINES non-empty lines end."""
    seen = 0
    offset = 0
    for line in text.split('\n'):
        offset += len(line) + 1
        if line.strip():
            seen += 1
        if seen >= TOP_LINES:
            break
    return offset


def _normalized_lines(text: str) -> str:
    return '\n'.join(normalize(line) for line in text.split('\n'))


def _page_matches(text: str) -> dict[Rule, float]:
    """Best weight of every rule on one page, with masking."""
    normalized = _normalized_lines(text)
    top_end = _top_region_end(normalized)
    masked = list(normalized)
    best: dict[Rule, float] = {}
    for rule, regex in _COMPILED:
        current = ''.join(masked)
        for match in regex.finditer(current):
            start, end = match.span()
            if end <= start:
                continue
            factor = 1.0 if start < top_end else TOP_FACTOR
            best[rule] = max(best.get(rule, 0.0), rule.weight * factor)
            for index in range(start, end):
                masked[index] = '\x00'
    return best


def classify(page_texts: list[str]) -> KindResult:
    best: dict[Rule, float] = {}
    for text in page_texts:
        for rule, weight in _page_matches(text).items():
            best[rule] = max(best.get(rule, 0.0), weight)
    scores: dict[str, float] = {}
    for rule, weight in best.items():
        if rule.kind and weight > 0:
            scores[rule.kind] = scores.get(rule.kind, 0.0) + weight
    ranked = sorted(scores.items(), key=lambda item: -item[1])
    if not ranked:
        return KindResult(None, 0.0, [], [], {})
    top_kind, top_score = ranked[0]
    second_kind, second_score = ranked[1] if len(ranked) > 1 else (None, 0.0)
    evidence = [rule.label for rule, weight in sorted(best.items(), key=lambda item: -item[1])
                if rule.kind == top_kind and weight > 0]
    rounded = {kind: round(score, 2) for kind, score in ranked}
    if top_score < THRESHOLD:
        return KindResult(None, 0.0, evidence, [f'kind not recognised (best {top_kind} {top_score:.2f})'], rounded)
    if second_score >= THRESHOLD and second_score >= AMBIGUITY_RATIO * top_score:
        warning = f'ambiguous kind: {top_kind} {top_score:.2f} vs {second_kind} {second_score:.2f}'
        return KindResult(None, 0.0, evidence, [warning], rounded)
    warnings = []
    if second_score >= THRESHOLD:
        warnings.append(f'also resembles {second_kind} ({second_score:.2f})')
    confidence = min(1.0, top_score / FULL_CONFIDENCE)
    return KindResult(top_kind, confidence, evidence, warnings, rounded)
