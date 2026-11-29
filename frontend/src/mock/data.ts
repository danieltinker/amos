// Sample data for the development mock (npm run build:mock). Never part of the production bundle.
// Identities are the seeded demo clients (000000001–000000003) and obviously invented extras.
import type * as T from '../types';

export interface MockDocument extends T.InboxItem {
  case_id: string | null;
  proposal: Partial<T.Proposal>;
  analysis: T.AnalysisSummary;
  sha256: string;
  byte_count: number;
  supersedes: string | null;
}

export interface MockContact extends T.Contact {
  client_id: string;
}

export interface MockUser extends T.StaffUser {
  password: string;
}

export interface MockDb {
  clients: T.ClientRecord[];
  cases: (Omit<T.CaseData, 'requirements' | 'documents' | 'missing' | 'received' | 'total' | 'approved' | 'client' | 'suggestions' | 'name'>)[];
  requirements: (T.Requirement & { case_id: string; owner_identifier: string; pending_client_request: { text: string; at: number } | null })[];
  documents: MockDocument[];
  contacts: MockContact[];
  grants: { contact_id: string; case_id: string }[];
  users: MockUser[];
  audit: T.AuditEntry[];
  problems: T.InboxProblem[];
  packets: T.Packet[];
  counter: number;
}

export const CATALOG: T.CatalogEntry[] = [
  { id: '106', label: 'טופס 106', group: 'הכנסות', hint: 'מקבלים מהמעסיק בסוף שנת המס, בדרך כלל עד סוף מרץ.' },
  { id: 'pension', label: 'אישור שנתי על קצבה / פנסיה', group: 'הכנסות', hint: 'נשלח מקרן הפנסיה או מחברת הביטוח שמשלמת את הקצבה.' },
  { id: 'unemployment', label: 'אישור על דמי אבטלה', group: 'הכנסות', hint: 'אפשר להוריד מאתר ביטוח לאומי, באזור האישי.' },
  { id: 'reserve_duty', label: 'אישור על תגמולי מילואים', group: 'הכנסות', hint: 'אפשר להוריד מאתר ביטוח לאומי, באזור האישי.' },
  { id: 'maternity', label: 'אישור על דמי לידה', group: 'הכנסות', hint: 'אפשר להוריד מאתר ביטוח לאומי, באזור האישי.' },
  { id: 'retirement', label: 'פרישה מעבודה / מענקי פרישה', group: 'הכנסות', hint: 'טופס 161 ואישורים מהמעסיק על מענק הפרישה.' },
  { id: 'nii_exempt', label: 'קצבאות פטורות מביטוח לאומי', group: 'הכנסות', hint: 'אישור שנתי מביטוח לאומי.' },
  { id: '857', label: 'טופס 857', group: 'הכנסות', hint: 'אישור על ניכוי מס במקור, מגיע ממי ששילם לכם.' },
  { id: 'rent_income', label: 'הכנסות משכר דירה', group: 'הכנסות', hint: 'חוזה השכירות ואישורי התשלום.' },
  { id: '867', label: 'אישור בנק 867', group: 'הכנסות', hint: 'אישור שנתי מהבנק על ריבית ורווחים. אפשר להוריד מאתר הבנק.' },
  { id: 'provident', label: 'אישור הפקדות לקופות', group: 'ניכויים וזיכויים', hint: 'אישור שנתי מחברת הביטוח, קרן הפנסיה או בית ההשקעות.' },
  { id: 'life_insurance', label: 'ביטוח חיים / אובדן כושר עבודה', group: 'ניכויים וזיכויים', hint: 'אישור שנתי מחברת הביטוח.' },
  { id: 'disabled_child', label: 'מסמכי ילד נטול יכולת', group: 'ניכויים וזיכויים', hint: 'האישור מהוועדה הרפואית.' },
  { id: 'id', label: 'צילום תעודת זהות', group: 'פרטים אישיים', hint: 'צילום ברור של שני הצדדים, כולל הספח.' },
  { id: 'vehicle_license', label: 'רישיון רכב', group: 'העסק', hint: 'צילום של רישיון הרכב בתוקף.' },
  { id: 'mandatory_insurance', label: 'ביטוח חובה', group: 'העסק', hint: 'הפוליסה או אישור התשלום.' },
  { id: 'comprehensive_insurance', label: 'ביטוח מקיף', group: 'העסק', hint: 'הפוליסה או אישור התשלום.' },
  { id: 'arnona', label: 'ארנונה', group: 'העסק', hint: 'החשבון התקופתי מהעירייה, או אישור תשלום.' },
  { id: 'business_insurance', label: 'ביטוח עסק', group: 'העסק', hint: 'הפוליסה או אישור התשלום.' },
  { id: 'receipt', label: 'קבלה', group: 'העסק', hint: '' },
  { id: 'tax_invoice', label: 'חשבונית מס', group: 'העסק', hint: '' },
  { id: 'pnl', label: 'דוח רווח והפסד', group: 'העסק', hint: '' },
  { id: 'other', label: 'מסמך אחר', group: 'אחר', hint: '' },
];

export const LABELS: Record<string, string> = Object.fromEntries(CATALOG.map(entry => [entry.id, entry.label]));

const HOUR = 3600;

function client(id: string, name: string, identifier: string, sector: T.Sector, occupation: string, phone: string): T.ClientRecord {
  return { id, name, identifier, entity_type: 'person', sector, occupation, phone, email: `${id}@example.invalid`, license: '', version: 1 };
}

function emptyDocument(id: string, at: number): MockDocument {
  return {
    id, filename: '', pages: 1, mime: 'application/pdf', status: 'needs_matching', version: 2, channel: 'paper', source: 'office',
    entry: 'manual', sender: '', sender_label: '', created_at: at, kind: null, kind_label: null, year: null, client: null,
    case_id: null, requirement_id: null, requirement_label: null, assigned_by: '', suggestion: null, explanation: '', meta: {},
    proposal: {}, analysis: {}, sha256: id.padEnd(64, '0'), byte_count: 48_000, supersedes: null,
    assigned_by_name: null, reviewed_by_name: null, readable_pages: [1],
  };
}

function ref(c: T.ClientRecord): T.ClientRef {
  return { id: c.id, name: c.name, identifier: c.identifier };
}

function suggestion(partial: Partial<T.Suggestion>): T.Suggestion {
  return {
    action: 'assign', confidence: 'high', client: null, case_id: null, requirement_id: null, kind: null, kind_label: null,
    year: null, owner_identifier: null, reasons: [], ...partial,
  };
}

const FIELDS_106: T.ExtractedField[] = [
  { label: 'הכנסה ממשכורת', source_code: '158', value: '120000.00', page: 1, evidence: 'Synthetic source field 158: 120000.00' },
  { label: 'מס שנוכה', source_code: '042', value: '12000.00', page: 2, evidence: 'Synthetic source field 042: 12000.00' },
];

export function seedDb(now: number): MockDb {
  const maya = client('demo-maya', 'מאיה לוי · דוגמה', '000000001', 'services', 'ייעוץ ועיצוב', '972500000001');
  const noam = client('demo-noam', 'נועם כהן · דוגמה', '000000002', 'shop', 'חנות שכונתית', '972500000002');
  const dana = client('demo-dana', 'דנה רז · דוגמה', '000000003', 'services', 'נותנת שירותים', '972500000003');
  const avi = client('demo-avi', 'אבי ניסיון · דוגמה', '000000004', 'services', 'צילום אירועים', '972500000004');
  const rotem = client('demo-rotem', 'רותם בדיקה · דוגמה', '000000005', 'other', 'שכיר/ה', '972500000005');
  const gilad = client('demo-gilad', 'גלעד הדגמה · דוגמה', '000000006', 'shop', 'מאפייה קטנה', '972500000006');
  const clients = [maya, noam, dana, avi, rotem, gilad];
  const profits: Record<string, number> = { 'demo-maya': 8_250_000, 'demo-noam': 6_840_000, 'demo-dana': 7_150_000, 'demo-avi': 9_100_000, 'demo-rotem': 0, 'demo-gilad': 5_200_000 };
  const kindsFor = (c: T.ClientRecord) => (c.sector === 'shop' ? ['867', 'arnona'] : c.sector === 'other' ? ['106', '867'] : ['106', 'provident']);

  const db: MockDb = { clients, cases: [], requirements: [], documents: [], contacts: [], grants: [], users: [], audit: [], problems: [], packets: [], counter: 100 };
  for (const c of clients) {
    for (const year of [2025, 2024]) {
      if (c.id === 'demo-avi' && year === 2024) continue;
      const caseId = `${c.id}-${year}`;
      db.cases.push({ id: caseId, client_id: c.id, year, version: 1, closed: false, profit_agorot: profits[c.id] || null, profit_source: 'נתון סינתטי לבדיקת כלל הסף' });
      for (const kind of kindsFor(c)) {
        db.requirements.push({
          id: `${caseId}-${kind}`, case_id: caseId, kind, label: LABELS[kind], issuer: kind === '106' ? 'EMPLOYER-A' : '',
          status: year === 2024 ? 'approved' : 'missing', reason: '', document_id: null, version: 1, owner_identifier: c.identifier, pending_client_request: null,
        });
      }
    }
    db.contacts.push({ id: `${c.id}-contact`, name: c.name, phone: c.phone, email: null, active: true, client_id: c.id, can_view_documents: true, created_at: now - 90 * 24 * HOUR });
    for (const caseItem of db.cases.filter(x => x.client_id === c.id)) db.grants.push({ contact_id: `${c.id}-contact`, case_id: caseItem.id });
  }
  db.requirements.find(r => r.id === 'demo-dana-2025-provident')!.pending_client_request = { text: 'אין לי את המסמך', at: now - 6 * HOUR };

  const docs: MockDocument[] = [];

  // 1. Email, confident suggestion: Maya's 106 for 2025.
  docs.push({
    ...emptyDocument('doc-email-106', now - 0.4 * HOUR), filename: 'טופס106_2025.pdf', pages: 2, channel: 'email', source: 'email', entry: 'connector',
    sender: 'maya.levi.demo@example.invalid', sender_label: 'maya.levi.demo@example.invalid',
    meta: { subject: 'טופס 106 לשנה שעברה', from_name: 'מאיה', body_preview: 'שלום, מצרפת את הטופס מהעבודה. תודה!' },
    suggestion: suggestion({ action: 'assign', confidence: 'high', client: ref(maya), case_id: 'demo-maya-2025', requirement_id: 'demo-maya-2025-106', kind: '106', kind_label: LABELS['106'], year: 2025, owner_identifier: '000000001', reasons: ['ת״ז 000000001 מופיעה במסמך', 'כותרת "טופס 106"', 'שנת המס 2025 מופיעה במסמך'] }),
    proposal: { kind: '106', year: 2025, owner_identifier: '000000001', issuer: 'EMPLOYER-A', pages_covered: [1, 2], complete: true, fields: FIELDS_106, provider: 'local', warnings: [] },
    analysis: { engine: 'local', kind: '106', year: 2025, readable_pages: [1, 2], warnings: ['במסמך מופיעה גם שנת 2024.'] },
  });
  // 2. WhatsApp photo, nothing recognised.
  docs.push({
    ...emptyDocument('doc-wa-unknown', now - 1.2 * HOUR), filename: 'IMG_2231.jpg', mime: 'image/jpeg', channel: 'whatsapp', source: 'whatsapp', entry: 'connector',
    sender: '972500000777', sender_label: '050-000-0777', meta: { caption: 'זה מה שביקשתם?' },
    explanation: 'התמונה לא ברורה מספיק כדי לקרוא אותה.',
  });
  // 3. WhatsApp bank statement, restricted, medium.
  docs.push({
    ...emptyDocument('doc-wa-867', now - 2.5 * HOUR), filename: 'אישור_שנתי_בנק.pdf', channel: 'whatsapp', source: 'whatsapp', entry: 'connector', status: 'restricted',
    sender: '972500000002', sender_label: 'נועם כהן (מספר מוכר)',
    suggestion: suggestion({ action: 'assign', confidence: 'high', client: ref(noam), case_id: 'demo-noam-2025', requirement_id: 'demo-noam-2025-867', kind: '867', kind_label: LABELS['867'], year: 2025, owner_identifier: '000000002', reasons: ['ת״ז 000000002 מופיעה במסמך', 'כותרת "אישור שנתי למס הכנסה"', 'שנת המס 2025 מופיעה במסמך'] }),
  });
  // 4. Paper, Avi has no case for 2026 yet.
  docs.push({
    ...emptyDocument('doc-paper-provident', now - 5 * HOUR), filename: 'סריקה_0412.pdf', channel: 'paper',
    suggestion: suggestion({ action: 'open_case', confidence: 'high', client: ref(avi), kind: 'provident', kind_label: LABELS.provident, year: 2026, owner_identifier: '000000004', reasons: ['ת״ז 000000004 מופיעה במסמך', 'כותרת "אישור שנתי על הפקדות"', 'שנת המס 2026 מופיעה במסמך'] }),
  });
  // 5. Email, an identifier nobody has.
  docs.push({
    ...emptyDocument('doc-email-new', now - 26 * HOUR), filename: '106-scan.pdf', channel: 'email', source: 'email', entry: 'connector',
    sender: 'new.person.demo@example.invalid', sender_label: 'new.person.demo@example.invalid', meta: { subject: 'מסמכים לדוח השנתי', from_name: 'פונה חדש' },
    suggestion: suggestion({ action: 'new_client', confidence: 'medium', kind: '106', kind_label: LABELS['106'], year: 2025, owner_identifier: '000000018', reasons: ['ת״ז 000000018 מופיעה במסמך', 'כותרת "טופס 106"'] }),
  });
  // 6. Email, only a name hint.
  docs.push({
    ...emptyDocument('doc-email-choose', now - 28 * HOUR), filename: 'אישור.pdf', channel: 'email', source: 'email', entry: 'connector',
    sender: 'family.demo@example.invalid', sender_label: 'family.demo@example.invalid', meta: { subject: 'אישור מהביטוח' },
    suggestion: suggestion({ action: 'choose_client', confidence: 'low', kind: 'provident', kind_label: LABELS.provident, year: 2025, reasons: ['כותרת "אישור שנתי על הפקדות"', 'השם "לוי" מופיע במסמך'] }),
  });
  // 7. Being read right now.
  docs.push({ ...emptyDocument('doc-queued', now - 60), filename: 'scan_0001.pdf', status: 'queued', channel: 'paper', version: 1 });
  // 8. Filed automatically: Dana's 106.
  docs.push({
    ...emptyDocument('doc-auto-dana', now - 3 * HOUR), filename: 'dana-106-2025.pdf', pages: 2, channel: 'portal', source: 'portal', entry: 'portal',
    sender_label: 'דנה רז (פורטל)', status: 'review', kind: '106', kind_label: LABELS['106'], year: 2025, client: ref(dana), case_id: 'demo-dana-2025',
    requirement_id: 'demo-dana-2025-106', requirement_label: LABELS['106'], assigned_by: 'auto',
    proposal: { kind: '106', year: 2025, owner_identifier: '000000003', issuer: 'EMPLOYER-A', pages_covered: [1, 2], complete: true, fields: FIELDS_106, provider: 'local', warnings: [] },
  });
  // 9. Filed by a colleague: Maya's provident.
  docs.push({
    ...emptyDocument('doc-staff-maya', now - 20 * HOUR), filename: 'הפקדות_2025.pdf', channel: 'email', source: 'email', entry: 'connector',
    sender_label: 'maya.levi.demo@example.invalid', status: 'review', kind: 'provident', kind_label: LABELS.provident, year: 2025, client: ref(maya),
    case_id: 'demo-maya-2025', requirement_id: 'demo-maya-2025-provident', requirement_label: LABELS.provident, assigned_by: 'u-michal', assigned_by_name: 'מיכל',
    proposal: { kind: 'provident', year: 2025, owner_identifier: '000000001', issuer: null, pages_covered: [1], complete: true, fields: [], provider: 'local', warnings: [] },
  });
  // 10. Completion requested: Noam's arnona.
  docs.push({
    ...emptyDocument('doc-completion', now - 50 * HOUR), filename: 'ארנונה.jpg', mime: 'image/jpeg', channel: 'whatsapp', source: 'whatsapp', entry: 'connector',
    sender_label: 'נועם כהן (מספר מוכר)', status: 'needs_completion', kind: 'arnona', kind_label: LABELS.arnona, year: 2025, client: ref(noam),
    case_id: 'demo-noam-2025', requirement_id: 'demo-noam-2025-arnona', requirement_label: LABELS.arnona, assigned_by: 'u-ronit', assigned_by_name: 'רונית', explanation: 'חסר העמוד השני של החשבון',
  });
  // 11. Approved last year.
  docs.push({
    ...emptyDocument('doc-approved', now - 300 * 24 * HOUR), filename: '106-2024.pdf', pages: 2, channel: 'portal', source: 'portal', entry: 'portal',
    sender_label: 'מאיה לוי (פורטל)', status: 'approved', kind: '106', kind_label: LABELS['106'], year: 2024, client: ref(maya),
    case_id: 'demo-maya-2024', requirement_id: 'demo-maya-2024-106', requirement_label: LABELS['106'], assigned_by: 'auto',
    proposal: { kind: '106', year: 2024, owner_identifier: '000000001', issuer: 'EMPLOYER-A', pages_covered: [1, 2], complete: true, fields: FIELDS_106, approved_fields: FIELDS_106, provider: 'fixture', warnings: [], reviewed_by: 'u-ronit', reviewed_at: now - 299 * 24 * HOUR },
    reviewed_by_name: 'רונית',
  });
  // 12. Dismissed.
  docs.push({
    ...emptyDocument('doc-dismissed', now - 30 * HOUR), filename: 'newsletter.pdf', channel: 'email', source: 'email', entry: 'connector',
    sender_label: 'news.demo@example.invalid', status: 'dismissed', explanation: 'סומן כלא רלוונטי.', dismiss_reason: 'פרסומת או הודעה כללית', assigned_by: '',
  });
  db.documents = docs;
  db.requirements.find(r => r.id === 'demo-dana-2025-106')!.status = 'received';
  db.requirements.find(r => r.id === 'demo-dana-2025-106')!.document_id = 'doc-auto-dana';
  db.requirements.find(r => r.id === 'demo-maya-2025-provident')!.status = 'received';
  db.requirements.find(r => r.id === 'demo-maya-2025-provident')!.document_id = 'doc-staff-maya';
  db.requirements.find(r => r.id === 'demo-noam-2025-arnona')!.status = 'needs_completion';
  db.requirements.find(r => r.id === 'demo-noam-2025-arnona')!.document_id = 'doc-completion';
  db.requirements.find(r => r.id === 'demo-noam-2025-arnona')!.reason = 'חסר העמוד השני של החשבון';
  db.requirements.find(r => r.id === 'demo-maya-2024-106')!.document_id = 'doc-approved';

  db.problems = [
    { id: 'p1', channel: 'email', sender_label: 'family.demo@example.invalid', created_at: now - 3.2 * HOUR, reason: 'attachment_unsupported', reason_text: 'במייל היה קובץ Word, ואת זה המערכת לא קוראת.', detail: 'בקשו מהשולח PDF או תמונה, או שמרו את הקובץ כ-PDF והוסיפו אותו ידנית.' },
    { id: 'p2', channel: 'whatsapp', sender_label: '050-000-0777', created_at: now - 7 * HOUR, reason: 'whatsapp_download_failed', reason_text: 'תמונה מוואטסאפ לא ירדה.', detail: 'ניסינו חמש פעמים. בקשו מהשולח לשלוח אותה שוב.' },
  ];

  db.users = [
    { id: 'u-ronit', username: 'ronit', display_name: 'רונית', role: 'admin', active: true, must_change_password: false, mfa_enabled: true, last_login_at: now - 0.5 * HOUR, created_at: now - 200 * 24 * HOUR, password: 'demo-password-1' },
    { id: 'u-michal', username: 'michal', display_name: 'מיכל', role: 'staff', active: true, must_change_password: false, mfa_enabled: false, last_login_at: now - 20 * HOUR, created_at: now - 200 * 24 * HOUR, password: 'demo-password-2' },
    { id: 'u-yael', username: 'yael', display_name: 'יעל', role: 'staff', active: true, must_change_password: true, mfa_enabled: false, last_login_at: null, created_at: now - 2 * 24 * HOUR, password: 'demo-password-3' },
    { id: 'u-esti', username: 'esti', display_name: 'אסתי', role: 'staff', active: false, must_change_password: false, mfa_enabled: false, last_login_at: now - 60 * 24 * HOUR, created_at: now - 400 * 24 * HOUR, password: 'demo-password-4' },
  ];

  db.audit = [
    { id: 'a1', actor: 'worker', action: 'document_processed', object_id: 'doc-auto-dana', details: { status: 'review' }, time: now - 3 * HOUR + 40 },
    { id: 'a2', actor: 'client', action: 'document_stored', object_id: 'doc-auto-dana', details: { source: 'portal' }, time: now - 3 * HOUR },
    { id: 'a3', actor: 'u-ronit', action: 'document_request_completion', object_id: 'doc-completion', details: {}, time: now - 49 * HOUR },
    { id: 'a4', actor: 'u-michal', action: 'document_assigned', object_id: 'doc-staff-maya', details: {}, time: now - 20 * HOUR + 300 },
    { id: 'a5', actor: 'u-ronit', action: 'client_created', object_id: 'demo-avi', details: {}, time: now - 52 * HOUR },
    { id: 'a6', actor: 'u-michal', action: 'document_dismissed', object_id: 'doc-dismissed', details: { reason: 'פרסומת או הודעה כללית' }, time: now - 29 * HOUR },
  ].sort((a, b) => b.time - a.time);
  return db;
}

export const FIXTURES: T.Fixture[] = [
  { id: '106', filename: '106.pdf', label: 'טופס 106 לדוגמה · שני עמודים' },
  { id: 'provident', filename: 'provident.pdf', label: 'אישור הפקדות לדוגמה' },
  { id: '106-other-person', filename: '106-other-person.pdf', label: 'טופס 106 של אדם אחר' },
];
