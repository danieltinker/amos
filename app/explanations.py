"""Why a document is waiting: a stable code and one true Hebrew sentence per code.

`documents.explanation_code` holds the code; `documents.explanation` holds the sentence. Staff
views carry both, so the UI can choose its own wording from the code. The sentences are safe in
the portal too: none names a client or a number.
"""

TEXT = {
    # Not read, or not to be filed automatically by rule.
    'unrecognised': 'לא זיהינו את סוג המסמך. אפשר לשייך אותו ידנית.',
    'whatsapp_restricted': 'הגיע בוואטסאפ מסוג רגיש או לא מזוהה, ולכן מחכה לשיוך במשרד.',
    'sender_not_authorised': 'השולח אינו איש קשר מורשה של לקוח, ולכן השיוך מחכה לאישור המשרד.',
    'model_owner': 'בעל המסמך הוצע על ידי הקריאה החיצונית ואינו מופיע בטקסט המסמך; נדרש שיוך במשרד.',
    'model_kind': 'סוג המסמך זוהה רק בקריאה החיצונית, ולכן הוא מחכה לשיוך במשרד.',
    'model_disagrees': 'הקריאה הנוספת לא התאימה לקריאה בשרת, ולכן המסמך מחכה לבדיקה במשרד.',
    'processing_failed': 'העיבוד נכשל. הקובץ נשמר ואפשר לשייך אותו ידנית.',
    'retries_exhausted': 'ניסיונות העיבוד הסתיימו. הקובץ נשמר ואפשר לשייך אותו ידנית.',
    # Whose, which year.
    'owner_unknown': 'לא מצאנו במסמך תעודת זהות של לקוח מהרשימה.',
    'several_candidates': 'במסמך יש פרטים שמתאימים ליותר מלקוח אחד; צריך לבחור.',
    'only_hints': 'לא מצאנו במסמך תעודת זהות של לקוח; יש רק סימנים חלשים למי הוא שייך, ולכן צריך לבחור.',
    'weak_hint': 'יש רק סימן אחד למי המסמך שייך (השולח, השם או בחירת המשרד), ולכן צריך לאשר.',
    'year_unknown': 'לא מצאנו במסמך את שנת המס.',
    'identity_conflict': 'במסמך מופיעה תעודת זהות שאינה של בעל השורה שנבחרה; צריך לבדוק.',
    # Which line.
    'not_on_list': 'המסמך אינו ברשימת החומרים של הלקוח לשנה זו.',
    'no_case': 'אין עדיין תיק ללקוח לשנת המס של המסמך.',
    'case_closed': 'התיק של הלקוח לשנה זו סגור.',
    'several_lines': 'ברשימת החומרים יש יותר משורה אחת שמתאימה; צריך לבחור.',
    'other_issuer': 'ברשימת החומרים יש מסמך כזה ממנפיק אחר; צריך לבחור שורה או להוסיף שורה.',
    'slot_taken': 'כבר התקבל מסמך לשורה הזו ברשימה.',
    'line_free': 'השורה ברשימה פנויה עכשיו; אפשר לשייך אליה את המסמך.',
    'line_changed': 'השורה ברשימה השתנתה בזמן הקריאה; צריך לבדוק.',
    'bad_source_reference': 'הפניה בקריאה לעמוד שאינו קיים; צריך לבדוק.',
    # Pages.
    'pages_missing': 'לפי המסמך יש בו יותר עמודים ממה שיש בקובץ; ייתכן שחסר עמוד.',
    'pages_extra': 'בקובץ יש יותר עמודים ממה שכתוב במסמך; ייתכן שצורף עמוד של מסמך אחר.',
    'pages_unreadable': 'חלק מהעמודים לא נקראו, ולכן צריך לבדוק את המסמך.',
    # Staff actions.
    'unassigned': 'השיוך בוטל; המסמך מחכה לשיוך.',
    'restored': 'הוחזר לטיפול; המסמך מחכה לשיוך.',
    'dismissed': 'המשרד טיפל במסמך זה; אין צורך בפעולה נוספת',
    'reopened': 'האישור נפתח מחדש; המסמך מחכה לבדיקה.',
}


def text(code: str) -> str:
    return TEXT.get(code, '')


def explain(doc, code: str):
    """Set both fields on a document."""
    doc.explanation_code = code
    doc.explanation = TEXT.get(code, '')
