"""Hebrew reading order: detect lines stored in visual (reversed) order and convert them.

A PDF draws glyphs left to right on the page. Hebrew is read right to left, so text taken from the
page in drawing order is "visual": every Hebrew word comes out reversed, while numbers and Latin
words still read left to right. Logical order is the order a person types and reads.

The detector relies on Hebrew final letters (ך ם ן ף ץ). In logical order they end a word and their
plain forms (כ מ נ פ צ) are common at the start of a word. A reversed word shows the opposite.
"""
import re

HEBREW_LETTER = '[א-ת]'
FINAL_FORMS = set('ךםןףץ')
PLAIN_FORMS = set('כמנפצ')
MIRRORED = str.maketrans('()[]{}<>', ')(][}{><')
# Frequent words of office documents. A reversed copy of one of them is a strong reversed vote.
COMMON_WORDS = frozenset("""
של את על עם או גם לא כל זה זו אשר בין לפי עד מס המס שנת לשנת שנה תאריך מספר שם סכום סך הכל
אישור טופס עמוד דף מתוך ביטוח קופת קרן גמל השתלמות פנסיה הפקדות עמית החברה המנהלת המעסיק
מעסיק העובד עובד זהות תיק ניכויים ניכוי במקור הכנסה הכנסות משכורת שכר ריבית דיבידנד בנק הבנק
לאומי המוסד דמי לידה אבטלה מילואים קבלה חשבונית ארנונה רישיון רכב חובה מקיף עסק כתובת טלפון
תשלום תשלומים שנוכה סינתטי לבדיקה אינו תקף מסמך חיים פוליסה המבוטח מבוטח שנתי לקוח
""".split())

_HEBREW = re.compile(HEBREW_LETTER)
_LATIN = re.compile('[A-Za-z]')
_HEBREW_WORD = re.compile(HEBREW_LETTER + '{2,}')
# A left-to-right token: letters/digits, with joiners such as . , : / - inside it.
# A leading % belongs to a reversed number such as "%81" (18%).
_LTR_TOKEN = re.compile(r"%?[A-Za-z0-9](?:[A-Za-z0-9@_%+.,:/'\-]*[A-Za-z0-9])?")
_HEBREW_RUN = re.compile(HEBREW_LETTER + '(?:[א-ת"\'\\s.\\-]*' + HEBREW_LETTER + ')?')


def order_evidence(line: str) -> tuple[int, int]:
    """Return (reversed_votes, logical_votes) for one line of text."""
    reversed_votes = 0
    logical_votes = 0
    for word in _HEBREW_WORD.findall(line):
        if word in COMMON_WORDS:
            logical_votes += 2
        if word[::-1] in COMMON_WORDS and word[::-1] != word:
            reversed_votes += 2
        first = word[0]
        last = word[-1]
        if first in FINAL_FORMS:
            reversed_votes += 1
        if last in PLAIN_FORMS:
            reversed_votes += 1
        if last in FINAL_FORMS:
            logical_votes += 1
        if first in PLAIN_FORMS:
            logical_votes += 1
    return reversed_votes, logical_votes


def is_hebrew_dominant(line: str) -> bool:
    hebrew = len(_HEBREW.findall(line))
    latin = len(_LATIN.findall(line))
    return hebrew > 0 and hebrew >= latin


def _ltr_runs(text: str) -> list[tuple[int, int]]:
    """Spans of left-to-right runs. Tokens separated by spaces join when either holds a Latin letter."""
    runs = []
    for match in _LTR_TOKEN.finditer(text):
        start, end = match.span()
        token_has_latin = bool(_LATIN.search(match.group()))
        if runs:
            previous_start, previous_end, previous_latin = runs[-1]
            gap = text[previous_end:start]
            if gap.isspace() and len(gap) <= 2 and (token_has_latin or previous_latin):
                runs[-1] = (previous_start, end, previous_latin or token_has_latin)
                continue
        runs.append((start, end, token_has_latin))
    return [(start, end) for start, end, _ in runs]


def visual_to_logical_rtl(line: str) -> str:
    """Convert one right-to-left line from visual to logical order (and back: it is an involution).

    Brackets are swapped: a correctly displayed right-to-left "(x)" sits on the page as "(x)" read
    left to right, so after reversal it would read ")x(".
    """
    flipped = line[::-1].translate(MIRRORED)
    pieces = []
    cursor = 0
    for start, end in _ltr_runs(flipped):
        pieces.append(flipped[cursor:start])
        pieces.append(flipped[start:end][::-1])
        cursor = end
    pieces.append(flipped[cursor:])
    return ''.join(pieces)


def visual_to_logical_ltr(line: str) -> str:
    """Convert a mostly left-to-right visual line: only the embedded Hebrew runs are reversed."""
    return _HEBREW_RUN.sub(lambda match: match.group()[::-1], line)


_STRONG = re.compile('[A-Za-z' + HEBREW_LETTER[1:-1] + ']')


def visual_is_right_to_left(line: str) -> bool:
    """Base direction of a visual line.

    The first letter in reading order sets the direction. Read right to left that letter is the
    rightmost one, read left to right the leftmost one. A Hebrew letter at the left edge therefore
    means right-to-left, Latin at both edges means left-to-right, and the mixed case is decided by
    which script has more letters.
    """
    letters = _STRONG.findall(line)
    if not letters:
        return False
    leftmost_hebrew = bool(_HEBREW.match(letters[0]))
    rightmost_hebrew = bool(_HEBREW.match(letters[-1]))
    if leftmost_hebrew:
        return True
    if not rightmost_hebrew:
        return False
    return is_hebrew_dominant(line)


def visual_line_to_logical(line: str, page_is_rtl: bool | None = None) -> str:
    """Convert a line read from the page left to right into logical order.

    `page_is_rtl` (the direction most lines of the page clearly have) decides a line whose edges
    disagree, Latin on the left and Hebrew on the right, such as `EMPLOYER-A :שם המעסיק`. Without
    it the letter count decides, as before.
    """
    if not _HEBREW.search(line):
        return line
    if page_is_rtl is not None and edges_disagree(line):
        rtl = page_is_rtl
    else:
        rtl = visual_is_right_to_left(line)
    return visual_to_logical_rtl(line) if rtl else visual_to_logical_ltr(line)


def edges_disagree(line: str) -> bool:
    """Latin letter at the left edge and Hebrew at the right: the base direction is ambiguous."""
    letters = _STRONG.findall(line)
    return bool(letters) and not _HEBREW.match(letters[0]) and bool(_HEBREW.match(letters[-1]))


def page_direction(lines) -> bool | None:
    """True when most Hebrew lines whose direction is clear read right to left; None if none is clear."""
    rtl = ltr = 0
    for line in lines:
        if not _HEBREW.search(line) or edges_disagree(line):
            continue
        if visual_is_right_to_left(line):
            rtl += 1
        else:
            ltr += 1
    if not rtl and not ltr:
        return None
    return rtl >= ltr


def repair_reversed_lines(text: str) -> tuple[str, int]:
    """Turn lines that still look reversed into logical order.

    Each line is judged on its own evidence. A Hebrew line with no evidence follows the majority of
    the lines that had evidence. Returns the text and the number of lines converted.
    """
    lines = text.split('\n')
    verdicts = []
    reversed_lines = 0
    logical_lines = 0
    for line in lines:
        reversed_votes, logical_votes = order_evidence(line)
        if reversed_votes > logical_votes:
            verdicts.append(True)
            reversed_lines += 1
        elif logical_votes > reversed_votes:
            verdicts.append(False)
            logical_lines += 1
        else:
            verdicts.append(None)
    page_is_reversed = reversed_lines > logical_lines
    converted = 0
    output = []
    for line, verdict in zip(lines, verdicts):
        undecided_hebrew = verdict is None and is_hebrew_dominant(line)
        if verdict or (undecided_hebrew and page_is_reversed):
            output.append(visual_to_logical_rtl(line))
            converted += 1
        else:
            output.append(line)
    return '\n'.join(output), converted
