from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

# Draft wording for the accountant to confirm (docs/plan/V0_2_SPEC.md §4).
# `hint` is one short client-facing sentence saying where the document comes from.
INCOME = 'הכנסות'
DEDUCTIONS = 'ניכויים וזיכויים'
PERSONAL = 'פרטים אישיים'
BUSINESS = 'העסק'
OTHER = 'אחר'

CATALOG = [
    {'id': '106', 'label': 'טופס 106', 'group': INCOME,
     'hint': 'מתקבל מהמעסיק בסוף כל שנת מס.'},
    {'id': 'pension', 'label': 'אישור שנתי על קצבה / פנסיה', 'group': INCOME,
     'hint': 'נשלח מקרן הפנסיה או מהגוף שמשלם את הקצבה.'},
    {'id': 'unemployment', 'label': 'אישור על דמי אבטלה', 'group': INCOME,
     'hint': 'אפשר להוריד מאתר הביטוח הלאומי.'},
    {'id': 'reserve_duty', 'label': 'אישור על תגמולי מילואים', 'group': INCOME,
     'hint': 'אפשר להוריד מאתר הביטוח הלאומי.'},
    {'id': 'maternity', 'label': 'אישור על דמי לידה', 'group': INCOME,
     'hint': 'אפשר להוריד מאתר הביטוח הלאומי.'},
    {'id': 'retirement', 'label': 'פרישה מעבודה / מענקי פרישה', 'group': INCOME,
     'hint': 'מתקבל מהמעסיק או מהקופה ששילמה את המענק.'},
    {'id': 'nii_exempt', 'label': 'קצבאות פטורות מביטוח לאומי', 'group': INCOME,
     'hint': 'אישור שנתי מאתר הביטוח הלאומי.'},
    {'id': '857', 'label': 'טופס 857', 'group': INCOME,
     'hint': 'מתקבל ממי שניכה מס במקור מתשלומים אליכם.'},
    {'id': 'rent_income', 'label': 'הכנסות משכר דירה', 'group': INCOME,
     'hint': 'חוזה שכירות או אישור על דמי השכירות שהתקבלו.'},
    {'id': '867', 'label': 'אישור בנק 867', 'group': INCOME,
     'hint': 'אישור שנתי מהבנק או מבית ההשקעות.'},
    {'id': 'provident', 'label': 'אישור הפקדות לקופות', 'group': DEDUCTIONS,
     'hint': 'אישור שנתי מקופת הגמל, קרן הפנסיה או קרן ההשתלמות.'},
    {'id': 'life_insurance', 'label': 'ביטוח חיים / אובדן כושר עבודה', 'group': DEDUCTIONS,
     'hint': 'אישור שנתי מחברת הביטוח.'},
    {'id': 'disabled_child', 'label': 'מסמכי ילד נטול יכולת', 'group': DEDUCTIONS,
     'hint': 'אישור מהביטוח הלאומי או מוועדה רפואית.'},
    {'id': 'id', 'label': 'צילום תעודת זהות', 'group': PERSONAL,
     'hint': 'צילום ברור של תעודת הזהות כולל הספח.'},
    {'id': 'vehicle_license', 'label': 'רישיון רכב', 'group': BUSINESS,
     'hint': 'צילום רישיון הרכב בתוקף.'},
    {'id': 'mandatory_insurance', 'label': 'ביטוח חובה', 'group': BUSINESS,
     'hint': 'פוליסת ביטוח החובה של הרכב.'},
    {'id': 'comprehensive_insurance', 'label': 'ביטוח מקיף', 'group': BUSINESS,
     'hint': 'פוליסת הביטוח המקיף של הרכב.'},
    {'id': 'arnona', 'label': 'ארנונה', 'group': BUSINESS,
     'hint': 'חשבון הארנונה של העסק מהרשות המקומית.'},
    {'id': 'business_insurance', 'label': 'ביטוח עסק', 'group': BUSINESS,
     'hint': 'פוליסת הביטוח של העסק.'},
    {'id': 'receipt', 'label': 'קבלה', 'group': BUSINESS,
     'hint': 'קבלה על תשלום הוצאה של העסק.'},
    {'id': 'tax_invoice', 'label': 'חשבונית מס', 'group': BUSINESS,
     'hint': 'חשבונית מס שקיבלתם מספק.'},
    {'id': 'pnl', 'label': 'דוח רווח והפסד', 'group': BUSINESS,
     'hint': 'הדוח השנתי של העסק, אם הוכן במקום אחר.'},
    {'id': 'other', 'label': 'מסמך אחר', 'group': OTHER,
     'hint': 'כל מסמך אחר שהמשרד ביקש.'},
]

KINDS = {item['id']: item['label'] for item in CATALOG}

class ExtractedField(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: str
    source_code: str | None = None
    value: str | None = None
    page: int = Field(ge=1)
    evidence: str = Field(max_length=500)
    target_code: str | None = None

class Proposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: str
    year: int | None = None
    owner_identifier: str | None = None
    issuer: str | None = None
    pages_covered: list[int]
    complete: bool = False
    fields: list[ExtractedField] = []
    provider: Literal['fixture', 'local', 'claude', 'manual']
    warnings: list[str] = []

class Review(BaseModel):
    version: int
    requirement_id: str
    decision: Literal['approve', 'request_completion'] = 'approve'
    reason: str = Field(default='', max_length=500)
    # Human-reviewed values are separate from model observations.
    fields: list[ExtractedField] | None = None
    # v0.2: an audited reason bypasses the proposal-contradiction check.
    override_reason: str | None = Field(default=None, min_length=5, max_length=500)
    # v0.2: staff confirm the page completeness themselves.
    confirm_complete: bool = False

class NewClient(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    identifier: str = Field(pattern=r'^\d{9}$')
    entity_type: Literal['person','business','couple','partnership','company'] = 'person'
    sector: Literal['services','shop','other'] = 'services'
    occupation: str = Field(default='', max_length=120)
    phone: str = Field(default='', max_length=30)
    email: str = Field(default='', max_length=160)
    license: str = Field(default='', max_length=120)
    year: int = Field(ge=2020, le=2100)
    requirements: list[str] = Field(default_factory=lambda:['106','provident'])
    # v0.2: also enrol the client's own phone/email as an authorised contact.
    enroll_contact: bool = False

class LiramTaxPacket(BaseModel):
    """Our proposed contract, NOT an existing Liram API."""
    schema_version: Literal['tik.tax-packet.v1'] = 'tik.tax-packet.v1'
    environment: Literal['simulator'] = 'simulator'
    case_id: str
    year: int
    case_version: int
    document_versions: dict[str, int]
    fields: list[dict]
    mapping_version: str = 'UNVERIFIED-LIRAM-MAPPING'


# Plain, gender-neutral labels for a client's line of business (V18).
SECTORS = {'services': 'מתן שירותים', 'shop': 'חנות', 'other': 'אחר'}
