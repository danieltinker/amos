from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

KINDS = {'106':'טופס 106', '867':'אישור בנק 867', 'provident':'אישור הפקדות לקופות',
         'vehicle_license':'רישיון רכב', 'mandatory_insurance':'ביטוח חובה',
         'comprehensive_insurance':'ביטוח מקיף', 'arnona':'ארנונה', 'business_insurance':'ביטוח עסק',
         'id':'צילום תעודת זהות', 'receipt':'קבלה', 'tax_invoice':'חשבונית מס', 'pnl':'דוח רווח והפסד'}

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
    provider: Literal['fixture', 'claude', 'manual']
    warnings: list[str] = []

class Review(BaseModel):
    version: int
    requirement_id: str
    decision: Literal['approve', 'request_completion'] = 'approve'
    reason: str = Field(default='', max_length=500)
    # Human-reviewed values are separate from model observations.
    fields: list[ExtractedField] | None = None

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
