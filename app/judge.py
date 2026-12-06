"""The judge between reading and filing (docs/plan/V0_3_WET_TEST_SPEC.md §3).

It decides whether a filing the local-only rule would make may go ahead. It can only hold, never
file: `pipeline._apply` files only when the local-only rule files **and** the verdict is `pass`.

Checks are `{code, ok, detail_code}` with codes only (no document text, no model text, no
numbers). Two kinds:

- Deterministic checks, computed from the local reading and the database before the gate (and the
  issuer check against the line the local rule chose, before filing). They are recorded on every
  run and decide, in `fallback` mode, whether the local reading is sufficient (`sufficient`).
  With `TIK_JUDGE_ENFORCE=yes` a failed one holds a filing the local rule would make, with its own
  explanation code (`HOLD_CODES`). Off by default: the seeded synthetic IDs fail the check digit
  on purpose, and nothing that files today may file differently.
- The model check, only when an external reading was merged: kind, year and owner equal to the
  local ones where both exist. A disagreement holds (`model_disagrees`), as before v0.3.
"""
from dataclasses import dataclass, field, asdict
import datetime
import re

from sqlalchemy import select

from .analysis.facts import id_check_digit_valid
from .analysis.types import normalize
from .contracts import KINDS
from .db import Document
from .identity import known_people

PASS, HOLD = 'pass', 'hold'
MIN_YEAR = 2000
# Forms that belong to one person: a second known person's ID on them is suspicious.
SINGLE_OWNER_KINDS = frozenset({'106', 'pension', 'unemployment', 'reserve_duty', 'maternity', 'retirement',
                                'nii_exempt', '857', 'provident', 'life_insurance', 'id'})


@dataclass(frozen=True)
class Check:
    code: str
    ok: bool | None          # None: not applicable here
    detail_code: str = ''

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Judgement:
    verdict: str = PASS
    checks: list = field(default_factory=list)
    hold_code: str | None = None

    def as_list(self) -> list[dict]:
        return [c.as_dict() for c in self.checks]


def _max_year() -> int:
    return datetime.date.today().year + 1


def quality(doc, local) -> float:
    """Share of the file's pages that gave readable text (0..1)."""
    pages = max(int(doc.pages or 0), 1)
    readable = {p for p in local.readable_pages() if 1 <= p <= pages}
    return round(len(readable) / pages, 3)


def local_checks(db, doc, local, owner, found) -> list[Check]:
    """The deterministic checks, from the local reading and the database only."""
    context = owner_context(local, owner)
    if owner:
        digit = Check('owner_check_digit', id_check_digit_valid(owner), '' if id_check_digit_valid(owner) else 'invalid')
        scope = Check('owner_in_scope', True)
    else:
        digit = Check('owner_check_digit', None, 'no_owner')
        scope = Check('owner_in_scope', False, 'several' if len(found) > 1 else 'none')
    year = local.year
    year_check = Check('year_plausible', None, 'no_year') if not year else \
        Check('year_plausible', MIN_YEAR <= year <= _max_year(), '' if MIN_YEAR <= year <= _max_year() else 'out_of_range')
    kind_check = _kind_check(local)
    page_quality = quality(doc, local)
    pages_check = Check('pages_readable', page_quality >= 1.0, '' if page_quality >= 1.0 else 'unreadable_pages')
    declared = local.declared_pages
    count_check = Check('page_count', None, 'not_declared') if declared is None else \
        Check('page_count', declared == doc.pages, '' if declared == doc.pages else
              ('pages_missing' if declared > doc.pages else 'pages_extra'))
    # People the document speaks about: known people, and any number labelled as a personal ID with
    # a valid check digit even when nobody knows it (an employee who is not a client, W1).
    people = known_people(db, [hit.value for hit in local.identifiers])
    people |= {hit.value for hit in local.identifiers if hit.context == 'person_id' and hit.checksum_valid}
    if local.kind in SINGLE_OWNER_KINDS:
        second = Check('second_person', len(people) <= 1, '' if len(people) <= 1 else 'second_person')
    else:
        second = Check('second_person', None, 'multi_owner_kind' if local.kind else 'no_kind')
    others = db.scalar(select(Document.id).where(Document.sha256 == doc.sha256, Document.id != doc.id).limit(1))
    duplicate = Check('duplicate_hash', others is None, '' if others is None else 'duplicate')
    return [digit, scope, context, year_check, kind_check, pages_check, count_check, second, duplicate]


# The explanation code of a hold, per deterministic check (Hebrew text in app/explanations.py).
HOLD_CODES = {
    'owner_check_digit': 'judge_check_digit', 'owner_in_scope': 'judge_owner', 'year_plausible': 'judge_year',
    'kind_evidence': 'judge_kind', 'owner_context': 'judge_owner_context',
    'reader_available': 'reader_unavailable', 'pages_readable': 'judge_pages', 'page_count': 'judge_page_count',
    'second_person': 'judge_second_person', 'duplicate_hash': 'judge_duplicate', 'issuer_line': 'judge_issuer',
}


# Every check code a run row can carry (the deterministic ones, then the model check).
CHECK_CODES = tuple(HOLD_CODES) + ('reader_agrees',)


def issuer_check(req, local_issuer, text='') -> Check:
    """The issuer printed on the document against the issuer of a line, by the same rule as filing
    (`filing.issuer_compatible`: equal after normalisation, or the line's issuer in the text)."""
    from .filing import issuer_compatible
    if not req.issuer:
        return Check('issuer_line', True, 'line_without_issuer')
    if local_issuer and normalize(local_issuer) == normalize(req.issuer):
        return Check('issuer_line', True, 'exact')
    if issuer_compatible(req.issuer, local_issuer, text):
        return Check('issuer_line', True, 'compatible')
    return Check('issuer_line', False, 'document_names_another_issuer' if local_issuer else 'issuer_not_found')


def reader_check(settings, route, external) -> Check | None:
    """`verify` with enforcement: a document the gate allowed to be sent files automatically only
    when a second reading arrived (and agreed: a disagreement is the model check's hold). Returns
    None when the rule does not apply (another mode, enforcement off, or the gate kept it local)."""
    if getattr(settings, 'external_mode', '') != 'verify' or not getattr(settings, 'judge_enforce', False):
        return None
    if route is None or not route.external:
        return None
    outcome = (external or {}).get('outcome') or 'not_called'
    return Check('reader_available', outcome == 'ok', outcome)


def first_failure(checks, skip=()):
    """The first failed deterministic check that can hold, or None."""
    return next((c for c in checks if c.ok is False and c.code in HOLD_CODES and c.code not in skip), None)


def seal(judgement):
    """The recorded verdict: never `pass` when a check failed, whether or not enforcement made it
    hold the document (W2). A filing made with enforcement off then shows verdict `hold` and
    `filed` true: the judge objected, and the setting let the local rule go ahead."""
    failed = first_failure(judgement.checks)
    if judgement.verdict == PASS and failed is not None:
        judgement.verdict = HOLD
        judgement.hold_code = judgement.hold_code or HOLD_CODES[failed.code]
    return judgement


# Contexts that say a number is not the person the document was issued to. `unknown` is not among
# them: scans whose label OCR could not read give `unknown` for the person's own number.
NON_PERSON_CONTEXTS = frozenset({'employer', 'deductions_file', 'company'})


def owner_context(local, owner) -> Check:
    """W13: the owner used for filing must not appear only as an employer, deductions file or
    company number. Measured on fixtures/he and the valid-ID samples, requiring `person_id`
    outright would hold two clean scans (labels lost to OCR), so only an exclusively non-person
    context fails."""
    if not owner:
        return Check('owner_context', None, 'no_owner')
    contexts = {hit.context for hit in local.identifiers if hit.value == owner}
    if contexts and contexts <= NON_PERSON_CONTEXTS:
        return Check('owner_context', False, 'not_person_context')
    return Check('owner_context', True, 'person_id' if 'person_id' in contexts else 'unlabelled')


NEGATION = r'(?:אינו|איננו|אינה|איננה|אינם|אין זה|אין זו|לא)'


def _kind_targets(kind):
    targets = [normalize(KINDS[kind])] if kind in KINDS else []
    if kind and kind.isdigit():
        targets.append(rf'(?:טופס|אישור)?\s*{kind}(?![0-9])')
    return targets


def kind_denied(local) -> bool:
    """The document's own text says it is not the kind it was classified as
    ("אישור זה אינו טופס 106")."""
    text = ' '.join(normalize(p.text or '') for p in local.pages)
    # The negation must stand right before the kind ("אינו טופס 106"), so "אינו טופס תקף" (the
    # synthetic banner) or a negation elsewhere on the line does not count.
    return any(re.search(rf'{NEGATION}\s+{target}', text) for target in _kind_targets(local.kind))


def _kind_check(local) -> Check:
    if not local.kind:
        return Check('kind_evidence', False, 'none')
    if kind_denied(local):
        return Check('kind_evidence', False, 'denied_in_text')
    if any(w.startswith(('also resembles', 'ambiguous kind')) for w in local.warnings):
        return Check('kind_evidence', False, 'competing_kind')
    return Check('kind_evidence', True)


def sufficient(local, owner, checks) -> bool:
    """`fallback` mode: the local reading is enough when it found the kind, the tax year and exactly
    one owner, and no deterministic check failed."""
    return bool(local is not None and local.kind and local.year and owner) and \
        not any(c.ok is False for c in checks)


def model_disagreements(local_kind, local_year, local_owner, reading) -> list[tuple]:
    """[(what, local value, reader value)] where both readings have a value and they differ."""
    out = []
    for what, mine, theirs in (('kind', local_kind, reading.kind), ('year', local_year, reading.year),
                               ('owner', local_owner, reading.owner_identifier)):
        if mine and theirs and mine != theirs:
            out.append((what, mine, theirs))
    # W13: the reply lists the local owner's number, but never as the person's own ID.
    roles = [i.category for i in getattr(reading, 'identifiers', []) if local_owner and i.value == local_owner]
    if roles and 'person_id' not in roles and not any(what == 'owner' for what, _, _ in out):
        out.append(('owner_role', local_owner, roles[0]))
    return out


def judge(checks, disagreements=(), external_merged=False) -> Judgement:
    """The verdict. Only the model check holds in this release (see the module docstring)."""
    result = Judgement(checks=list(checks))
    if external_merged:
        detail = ','.join(sorted(what for what, _, _ in disagreements))
        result.checks.append(Check('reader_agrees', not disagreements, detail))
    if disagreements:
        result.verdict, result.hold_code = HOLD, 'model_disagrees'
    return result
