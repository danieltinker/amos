// An in-browser stand-in for the Tik API, answering in exactly the shapes of spec §7 and the v0.1
// endpoints. Development only (npm run build:mock); the production bundle never links it.
import type * as T from '../types';
import { CATALOG, FIXTURES, LABELS, seedDb, type MockDb, type MockDocument } from './data';

interface Reply {
  status: number;
  body: unknown;
}

const DB_KEY = 'tik-mock-db-v2';
const ME_KEY = 'tik-mock-me-v2';

function now(): number {
  return Date.now() / 1000;
}

function load(): MockDb {
  const saved = sessionStorage.getItem(DB_KEY);
  if (saved) return JSON.parse(saved) as MockDb;
  return seedDb(now());
}

let db = load();
let me: T.Me | null = JSON.parse(sessionStorage.getItem(ME_KEY) ?? 'null');

function save() {
  sessionStorage.setItem(DB_KEY, JSON.stringify(db));
  sessionStorage.setItem(ME_KEY, JSON.stringify(me));
}

function ok(body: unknown): Reply {
  return { status: 200, body };
}

function fail(status: number, message: string, code = ''): Reply {
  return { status, body: { detail: code ? { code, message } : message } };
}

function nextId(prefix: string): string {
  db.counter += 1;
  return `${prefix}-${db.counter}`;
}

function audit(action: string, objectId: string, details: Record<string, unknown> = {}) {
  db.audit.unshift({ id: nextId('a'), actor: me?.actor_id ?? 'worker', action, object_id: objectId, details, time: now() });
}

// ---------- derived views ----------

function clientOf(id: string): T.ClientRecord | undefined {
  return db.clients.find(c => c.id === id);
}

function caseData(caseId: string, clientView = false): T.CaseData {
  const base = db.cases.find(c => c.id === caseId)!;
  const client = clientOf(base.client_id)!;
  const reqs = db.requirements.filter(r => r.case_id === caseId);
  const docs = db.documents.filter(d => d.case_id === caseId).sort((a, b) => b.created_at - a.created_at);
  const requirements = reqs.map(({ case_id: _case, ...r }) => (clientView ? { ...r, owner_identifier: undefined } : r));
  const documents: T.CaseDocument[] = docs.map(d => ({
    id: d.id, case_id: d.case_id, filename: d.filename, mime: d.mime, pages: d.pages, source: d.source, status: d.status,
    requirement_id: d.requirement_id, version: d.version, created_at: d.created_at, explanation: d.explanation,
    ...(clientView ? {} : { proposal: d.proposal as T.Proposal, sha256: d.sha256, byte_count: d.byte_count, supersedes: d.supersedes }),
  }));
  const result: T.CaseData = {
    id: base.id, client_id: base.client_id, name: client.name, year: base.year, version: base.version, closed: base.closed,
    requirements, documents,
    missing: reqs.filter(r => r.status === 'missing' || r.status === 'needs_completion').length,
    received: reqs.filter(r => r.status === 'received' || r.status === 'approved').length,
    total: reqs.length,
    approved: reqs.filter(r => r.status === 'approved' || r.status === 'not_required').length,
  };
  if (clientView) return result;
  const extra = client.sector === 'services' ? ['mandatory_insurance', 'comprehensive_insurance', 'vehicle_license'] : client.sector === 'shop' ? ['arnona', 'business_insurance'] : [];
  const profit = base.profit_agorot ?? null;
  return {
    ...result, profit_agorot: profit, profit_source: base.profit_source, client,
    suggestions: profit !== null && profit > 7_000_000 ? extra.filter(k => !reqs.some(r => r.kind === k)).map(k => ({ kind: k, label: LABELS[k] })) : [],
  };
}

function inboxItem(doc: MockDocument): T.InboxItem {
  const { proposal: _p, analysis: _a, sha256: _s, byte_count: _b, supersedes: _x, ...item } = doc;
  const suggestion = doc.suggestion ? { ...doc.suggestion, requirement_options: doc.suggestion.requirement_options ?? [] } : null;
  return { ...item, suggestion, meta: { ...doc.meta } };
}

function actorDisplay(actor: string): string | null {
  if (!actor) return null;
  if (['worker', 'auto', 'system', 'connector'].includes(actor)) return 'המערכת';
  const contact = db.contacts.find(c => c.id === actor);
  if (contact) return contact.name;
  return db.users.find(u => u.id === actor)?.display_name ?? actor;
}

function historyEntry(entry: T.AuditEntry): T.HistoryEntry {
  const doc = db.documents.find(d => d.id === entry.object_id);
  const caseItem = db.cases.find(c => c.id === (doc?.case_id ?? entry.object_id));
  const clientRecord = clientOf(caseItem?.client_id ?? entry.object_id);
  return {
    id: entry.id, time: entry.time, action: entry.action, actor: entry.actor, actor_name: actorDisplay(entry.actor),
    object_id: entry.object_id, details: entry.details,
    client: clientRecord ? { id: clientRecord.id, name: clientRecord.name } : null,
    document: doc ? { id: doc.id, filename: doc.filename, kind_label: doc.kind_label } : null,
    year: doc?.year ?? caseItem?.year ?? null,
  };
}

const TABS: Record<T.InboxTab, T.DocumentStatus[]> = {
  todo: ['queued', 'needs_matching', 'restricted'],
  review: ['review', 'needs_completion'],
  done: ['approved', 'dismissed', 'superseded'],
};

function inbox(params: URLSearchParams): T.InboxResponse {
  const tab = (params.get('tab') ?? 'todo') as T.InboxTab;
  const channel = params.get('channel') ?? '';
  const q = (params.get('q') ?? '').trim().toLowerCase();
  const counts = { todo: 0, review: 0, done: 0, problems: db.problems.length };
  for (const doc of db.documents) for (const key of Object.keys(TABS) as T.InboxTab[]) if (TABS[key].includes(doc.status)) counts[key] += 1;
  const items = db.documents
    .filter(d => TABS[tab].includes(d.status))
    .filter(d => !channel || d.channel === channel)
    .filter(d => !q || [d.filename, d.client?.name, d.client?.identifier, d.suggestion?.client?.name, d.sender_label].join(' ').toLowerCase().includes(q))
    .sort((a, b) => b.created_at - a.created_at)
    .slice(0, Number(params.get('limit') ?? 50))
    .map(inboxItem);
  return { counts, items, problems: tab === 'todo' ? db.problems : [] };
}

function documentDetail(doc: MockDocument): T.DocumentDetail {
  return {
    ...inboxItem(doc), proposal: doc.proposal as T.Proposal, analysis: doc.analysis, sha256: doc.sha256, byte_count: doc.byte_count,
    supersedes: doc.supersedes,
    notes: (doc.analysis?.warnings ?? []).filter(text => /[\u0590-\u05ff]/.test(text)),
    history: db.audit.filter(entry => entry.object_id === doc.id).map(({ actor, action, details, time }) => ({ actor, action, details, time })),
  };
}

function clientSummary(c: T.ClientRecord): T.ClientListItem {
  return {
    id: c.id, name: c.name, identifier: c.identifier, phone: c.phone, email: c.email, occupation: c.occupation, sector: c.sector,
    entity_type: c.entity_type, version: c.version,
    cases: db.cases.filter(x => x.client_id === c.id).map(x => {
      const data = caseData(x.id);
      return { id: x.id, year: x.year, missing: data.missing, received: data.received, approved: data.approved, total: data.total, closed: x.closed };
    }),
  };
}

function clientList(params: URLSearchParams): T.ClientList {
  const q = (params.get('q') ?? '').trim().toLowerCase();
  const digits = q.replace(/\D/g, '');
  const items = db.clients
    .filter(c => !q || c.name.toLowerCase().includes(q) || (digits.length > 2 && (c.identifier.includes(digits) || c.phone.includes(digits.replace(/^0/, '')))) || c.email.includes(q))
    .map(clientSummary)
    .sort((a, b) => a.name.localeCompare(b.name, 'he'));
  return { total: items.length, items: items.slice(0, Number(params.get('limit') ?? 50)) };
}

// ---------- intake and the pretend analysis ----------

function guessKind(filename: string): string | null {
  const name = filename.toLowerCase();
  if (name.includes('106')) return '106';
  if (name.includes('provident') || name.includes('הפקד')) return 'provident';
  if (name.includes('867') || name.includes('בנק')) return '867';
  if (name.includes('ארנונה') || name.includes('arnona')) return 'arnona';
  return null;
}

function guessOwner(filename: string, hint?: string): T.ClientRecord | undefined {
  if (hint) return clientOf(hint);
  if (filename.includes('other-person')) return undefined;
  if (filename.includes('106') || filename.includes('provident')) return clientOf('demo-maya');
  return db.clients.find(c => filename.includes(c.identifier));
}

/** Plays the part of the server's analysis a moment after an upload. */
function analyseLater(docId: string, hintClient?: string, hintYear?: number) {
  window.setTimeout(() => {
    const doc = db.documents.find(d => d.id === docId);
    if (!doc || doc.status !== 'queued') return;
    const kind = guessKind(doc.filename);
    const owner = guessOwner(doc.filename, hintClient);
    const year = hintYear ?? 2025;
    doc.version += 1;
    if (!kind) {
      doc.status = 'needs_matching';
      doc.explanation = 'לא הצלחנו לזהות איזה מסמך זה.';
      if (owner) doc.suggestion = { action: 'choose_client', confidence: 'low', client: null, case_id: null, requirement_id: null, kind: null, kind_label: null, year: null, owner_identifier: null, reasons: [`נבחר הלקוח ${owner.name}`] };
    } else if (!owner) {
      doc.status = 'needs_matching';
      doc.suggestion = { action: 'new_client', confidence: 'medium', client: null, case_id: null, requirement_id: null, kind, kind_label: LABELS[kind], year, owner_identifier: '000000026', reasons: ['ת״ז 000000026 מופיעה במסמך', `כותרת "${LABELS[kind]}"`] };
    } else {
      const caseItem = db.cases.find(c => c.client_id === owner.id && c.year === year);
      const req = db.requirements.find(r => r.case_id === caseItem?.id && r.kind === kind && !r.document_id && r.status !== 'not_required');
      const reasons = [`ת״ז ${owner.identifier} מופיעה במסמך`, `כותרת "${LABELS[kind]}"`, `שנת המס ${year} מופיעה במסמך`];
      if (caseItem && req && doc.channel !== 'whatsapp') {
        Object.assign(doc, { status: 'review', kind, kind_label: LABELS[kind], year, client: { id: owner.id, name: owner.name, identifier: owner.identifier }, case_id: caseItem.id, requirement_id: req.id, requirement_label: req.label, assigned_by: 'auto' });
        doc.proposal = { kind, year, owner_identifier: owner.identifier, issuer: null, pages_covered: [1], complete: true, fields: [], provider: 'local', warnings: [] };
        req.status = 'received';
        req.document_id = doc.id;
        req.version += 1;
        audit('document_processed', doc.id, { status: 'review' });
      } else {
        doc.status = doc.channel === 'whatsapp' ? 'restricted' : 'needs_matching';
        doc.suggestion = { action: !caseItem ? 'open_case' : req ? 'assign' : 'add_requirement', confidence: 'high', client: { id: owner.id, name: owner.name, identifier: owner.identifier }, case_id: caseItem?.id ?? null, requirement_id: req?.id ?? null, kind, kind_label: LABELS[kind], year, owner_identifier: owner.identifier, reasons };
      }
    }
    save();
  }, 2200);
}

function storeUpload(form: FormData, channel: T.Channel, source: T.DocumentSource, entry: T.DocumentEntry, caseId: string | null): T.UploadResponse {
  const file = form.get('file') as File;
  const key = String(form.get('upload_id'));
  const existing = db.documents.find(d => d.sha256 === key);
  if (existing) return { receipt_id: existing.id, stored: true, duplicate: true, document: caseData(existing.case_id ?? db.cases[0].id).documents[0], message: 'הקובץ כבר התקבל. אין צורך לשלוח שוב' };
  const id = nextId('doc');
  const sender = String(form.get('sender') ?? '');
  const doc: MockDocument = {
    id, filename: file.name, pages: 1, mime: file.type || 'application/pdf', status: 'queued', version: 1, channel, source, entry,
    sender, sender_label: sender, created_at: now(), kind: null, kind_label: null, year: null, client: null, case_id: caseId,
    requirement_id: null, requirement_label: null, assigned_by: '', suggestion: null, explanation: '', meta: {},
    proposal: {}, analysis: {}, sha256: key, byte_count: file.size, supersedes: null,
    assigned_by_name: null, reviewed_by_name: null, readable_pages: [1],
  };
  db.documents.unshift(doc);
  audit('document_stored', id, { source });
  const hint = String(form.get('client_id') ?? '') || (caseId ? db.cases.find(c => c.id === caseId)?.client_id : undefined);
  const year = Number(form.get('year')) || (caseId ? db.cases.find(c => c.id === caseId)?.year : undefined);
  analyseLater(id, hint || undefined, year || undefined);
  save();
  const document: T.CaseDocument = { id, case_id: caseId, filename: file.name, mime: doc.mime, pages: 1, source, status: 'queued', requirement_id: null, version: 1, created_at: doc.created_at, explanation: '' };
  return { receipt_id: id, stored: true, duplicate: false, document, message: 'קיבלנו את הקובץ. הוא ממתין לבדיקת המשרד' };
}

// ---------- document actions ----------

function freeRequirement(doc: MockDocument) {
  const req = db.requirements.find(r => r.id === doc.requirement_id);
  if (req && req.document_id === doc.id) {
    req.document_id = null;
    req.status = 'missing';
    req.version += 1;
  }
}

function assign(doc: MockDocument, body: T.AssignRequest): Reply {
  if (body.version !== doc.version) return fail(409, 'עובדת אחרת עדכנה את המסמך. רעננו ונסו שוב.', 'conflict');
  const client = clientOf(body.client_id);
  if (!client) return fail(404, 'הלקוח לא נמצא.');
  let caseItem = db.cases.find(c => c.client_id === client.id && c.year === body.year);
  const created = { case: false, requirement: false };
  if (!caseItem) {
    if (!body.create_case) return fail(409, `ללקוח אין תיק לשנת ${body.year}.`, 'no_case');
    caseItem = { id: `${client.id}-${body.year}`, client_id: client.id, year: body.year, version: 1, closed: false, profit_agorot: null, profit_source: '' };
    db.cases.push(caseItem);
    created.case = true;
  }
  const owner = body.owner_identifier || client.identifier;
  let req = db.requirements.find(r => r.id === body.requirement_id) ?? db.requirements.find(r => r.case_id === caseItem!.id && r.kind === body.kind && r.owner_identifier === owner && r.status !== 'not_required');
  if (!req) {
    req = { id: nextId('req'), case_id: caseItem.id, kind: body.kind, label: LABELS[body.kind] ?? 'מסמך', issuer: body.issuer ?? '', status: 'missing', reason: '', document_id: null, version: 1, owner_identifier: owner, pending_client_request: null };
    db.requirements.push(req);
    created.requirement = true;
  }
  if (req.document_id && req.document_id !== doc.id) return fail(409, 'כבר יש מסמך במקום הזה בתיק. אם זה תיקון, פתחו את המסמך הקודם קודם.', 'slot_taken');
  freeRequirement(doc);
  req.document_id = doc.id;
  req.status = 'received';
  req.version += 1;
  Object.assign(doc, {
    status: 'review', case_id: caseItem.id, requirement_id: req.id, requirement_label: req.label, kind: body.kind, kind_label: LABELS[body.kind],
    year: body.year, client: { id: client.id, name: client.name, identifier: client.identifier }, assigned_by: me?.actor_id ?? '',
    assigned_by_name: me?.display_name ?? null,
    suggestion: null, version: doc.version + 1, explanation: '',
  });
  audit('document_assigned', doc.id, {});
  save();
  return ok({ document: documentDetail(doc), case: caseData(caseItem.id), requirement: req, created });
}

function review(doc: MockDocument, body: T.ReviewRequest): Reply {
  if (body.version !== doc.version) return fail(409, 'עובדת אחרת עדכנה את המסמך. רעננו ונסו שוב.');
  const req = db.requirements.find(r => r.id === body.requirement_id);
  if (!req) return fail(404, 'מסמך או דרישה לא נמצאו');
  doc.version += 1;
  req.version += 1;
  if (body.decision === 'request_completion') {
    doc.status = 'needs_completion';
    req.status = 'needs_completion';
    req.reason = body.reason ?? '';
    doc.explanation = body.reason ?? '';
  } else {
    doc.status = 'approved';
    req.status = 'approved';
    doc.proposal = { ...doc.proposal, approved_fields: body.fields ?? doc.proposal.fields ?? [], reviewed_by: me?.actor_id, reviewed_at: now() };
    doc.reviewed_by_name = me?.display_name ?? null;
  }
  audit('document_' + body.decision, doc.id, { requirement_id: req.id });
  save();
  return ok(documentDetail(doc));
}

// ---------- the router ----------

type Handler = (match: RegExpMatchArray, ctx: { json: any; form: FormData | undefined; params: URLSearchParams }) => Reply;

function staffOnly(): Reply | null {
  if (!me) return fail(401, 'נדרשת כניסה');
  if (me.role !== 'staff') return fail(403, 'אין הרשאה');
  return null;
}

function signedIn(): Reply | null {
  return me ? null : fail(401, 'נדרשת כניסה');
}

const routes: [string, RegExp, Handler][] = [
  ['GET', /^\/config$/, () => ok({ environment: 'test', product: 'תיק', version: '0.2.0-mock', test_login: true, portal_enabled: true, mfa_required: false })],
  ['GET', /^\/me$/, () => (me ? ok(me) : fail(401, 'נדרשת כניסה'))],
  ['POST', /^\/auth\/logout$/, () => { me = null; save(); return ok({ ok: true }); }],
  ['POST', /^\/auth\/staff-login$/, (_m, { json }) => {
    const user = db.users.find(u => u.username === String(json.username).toLowerCase() && u.active);
    if (!user || user.password !== json.password) return fail(401, 'שם המשתמש או הסיסמה לא נכונים', 'invalid');
    if (user.mfa_enabled && !json.code) return fail(401, 'נדרש קוד', 'mfa_required');
    me = { role: 'staff', actor_id: user.id, csrf: 'mock', display_name: user.display_name, is_admin: user.role === 'admin', must_change_password: user.must_change_password, mfa_enabled: user.mfa_enabled };
    user.last_login_at = now();
    save();
    return ok({ role: 'staff', actor_id: user.id, display_name: user.display_name, csrf: 'mock', is_admin: user.role === 'admin' });
  }],
  ['POST', /^\/test\/staff-login$/, (_m, { params }) => {
    const n = Number(params.get('employee') ?? 1);
    const user = db.users[Math.min(n, db.users.length) - 1];
    me = { role: 'staff', actor_id: user.id, csrf: 'mock', display_name: user.display_name, is_admin: user.role === 'admin', must_change_password: false, mfa_enabled: user.mfa_enabled };
    save();
    return ok({ role: 'staff', actor_id: user.id, csrf: 'mock', test_only: true });
  }],
  ['POST', /^\/auth\/request-code$/, () => ok({ challenge_id: 'mock-challenge', message: 'אם הפרטים מוכרים למשרד, נשלח קוד כניסה', test_outbox_code: '123456', test_only: true })],
  ['POST', /^\/auth\/verify$/, (_m, { json }) => {
    if (json.code !== '123456') return fail(401, 'הקוד אינו תקף או שפג תוקפו');
    me = { role: 'client', actor_id: 'demo-maya-contact', csrf: 'mock' };
    save();
    return ok({ role: 'client', csrf: 'mock' });
  }],
  ['POST', /^\/auth\/staff\/password$/, (_m, { json }) => {
    if (String(json.new).length < 12) return fail(422, 'הסיסמה צריכה להיות באורך 12 תווים לפחות.', 'weak_password');
    if (me) me.must_change_password = false;
    save();
    return ok({ ok: true, csrf: 'mock' });
  }],
  ['POST', /^\/auth\/staff\/mfa\/setup$/, () => ok({ secret: 'JBSWY3DPEHPK3PXPJBSWY3DP', otpauth_uri: 'otpauth://totp/Tik:demo?secret=JBSWY3DPEHPK3PXPJBSWY3DP' })],
  ['POST', /^\/auth\/staff\/mfa\/(enable|disable)$/, () => ok({ ok: true })],
  ['GET', /^\/catalog$/, () => ok(LABELS)],
  ['GET', /^\/catalog\/details$/, () => ok(CATALOG)],

  ['GET', /^\/cases$/, (_m, { params }) => {
    const denied = signedIn();
    if (denied) return denied;
    const year = Number(params.get('year')) || null;
    let list = db.cases.filter(c => !year || c.year === year);
    if (me!.role === 'client') list = list.filter(c => db.grants.some(g => g.contact_id === me!.actor_id && g.case_id === c.id));
    return ok(list.sort((a, b) => b.year - a.year).map(c => caseData(c.id, me!.role === 'client')));
  }],
  ['GET', /^\/cases\/([^/]+)$/, m => ok(caseData(m[1], me?.role === 'client'))],
  ['POST', /^\/cases\/([^/]+)\/requirements$/, (m, { json }) => {
    const caseItem = db.cases.find(c => c.id === m[1]);
    if (!caseItem) return fail(409, 'התיק אינו פתוח');
    if (db.requirements.some(r => r.case_id === m[1] && r.kind === json.kind && r.owner_identifier === json.owner_identifier && r.issuer === (json.issuer ?? ''))) return fail(409, 'המסמך הזה כבר ברשימה');
    db.requirements.push({ id: nextId('req'), case_id: m[1], kind: json.kind, label: json.label || LABELS[json.kind], issuer: json.issuer ?? '', status: 'missing', reason: '', document_id: null, version: 1, owner_identifier: json.owner_identifier, pending_client_request: null });
    audit('requirement_added', m[1], { kind: json.kind });
    save();
    return ok(caseData(m[1]));
  }],
  ['POST', /^\/requirements\/([^/]+)\/not-required$/, (m, { json }) => {
    const req = db.requirements.find(r => r.id === m[1]);
    if (!req) return fail(404, 'דרישה לא נמצאה');
    if (me?.role === 'client') {
      req.pending_client_request = { text: json.reason, at: now() };
      audit('not_required_requested', req.id, { reason: json.reason });
      save();
      return ok({ ok: true, pending_office_review: true });
    }
    if (req.version !== json.version) return fail(409, 'הדרישה השתנתה');
    Object.assign(req, { status: 'not_required', reason: json.reason, version: req.version + 1, pending_client_request: null });
    audit('requirement_waived', req.id, { reason: json.reason });
    save();
    return ok({ ok: true, pending_office_review: false });
  }],
  ['POST', /^\/cases\/([^/]+)\/uploads$/, (m, { form }) => {
    const portal = me?.role === 'client';
    return ok(storeUpload(form!, portal ? 'portal' : 'paper', portal ? 'portal' : 'office', portal ? 'portal' : 'manual', m[1]));
  }],

  ['GET', /^\/inbox$/, (_m, { params }) => staffOnly() ?? ok(inbox(params))],
  ['POST', /^\/intake\/uploads$/, (_m, { form }) => staffOnly() ?? ok(storeUpload(form!, String(form!.get('channel')) as T.Channel, 'office', 'manual', null))],
  ['POST', /^\/intake\/email-file$/, (_m, { form }) => {
    const file = form!.get('file') as File;
    const pdf = new File([new Uint8Array(10)], file.name.replace(/\.eml$/i, '') + '-106.pdf', { type: 'application/pdf' });
    const inner = new FormData();
    inner.append('file', pdf);
    inner.append('upload_id', String(form!.get('upload_id')) + '-1');
    const stored = storeUpload(inner, 'email', 'office', 'manual', null);
    const doc = db.documents.find(d => d.id === stored.receipt_id)!;
    doc.sender = 'family.demo@example.invalid';
    doc.sender_label = doc.sender;
    doc.meta = { subject: 'המסמכים לדוח', from_name: 'משפחת דוגמה', body_preview: 'מצורפים המסמכים. תודה רבה!' };
    save();
    return ok({ message: { from: doc.sender, from_name: 'משפחת דוגמה', subject: 'המסמכים לדוח', date: new Date().toUTCString() }, documents: [{ document: stored.document, duplicate: false }], skipped: [{ filename: 'logo.png', reason: 'תמונה קטנה מחתימת המייל' }, { filename: 'הסכם.docx', reason: 'קובץ Word. בקשו PDF או תמונה.' }] });
  }],

  ['GET', /^\/documents$/, () => staffOnly() ?? ok(db.cases.flatMap(c => caseData(c.id).documents).concat(db.documents.filter(d => !d.case_id).map(d => ({ id: d.id, case_id: null, filename: d.filename, mime: d.mime, pages: d.pages, source: d.source, status: d.status, requirement_id: null, version: d.version, created_at: d.created_at, explanation: d.explanation, proposal: d.proposal as T.Proposal }))))],
  ['GET', /^\/documents\/([^/]+)$/, m => withDoc(m[1], doc => ok(documentDetail(doc)))],
  ['POST', /^\/documents\/([^/]+)\/assign$/, (m, { json }) => withDoc(m[1], doc => assign(doc, json))],
  ['POST', /^\/documents\/([^/]+)\/review$/, (m, { json }) => withDoc(m[1], doc => review(doc, json))],
  ['POST', /^\/documents\/([^/]+)\/dismiss$/, (m, { json }) => withDoc(m[1], doc => {
    freeRequirement(doc);
    Object.assign(doc, { status: 'dismissed', explanation: 'סומן כלא רלוונטי.', dismiss_reason: json.reason, version: doc.version + 1 });
    audit('document_dismissed', doc.id, { reason: json.reason });
    save();
    return ok(documentDetail(doc));
  })],
  ['POST', /^\/documents\/([^/]+)\/restore$/, (m, { json }) => withDoc(m[1], doc => {
    if (doc.status !== 'dismissed') return fail(409, 'אפשר להחזיר רק מסמך שסומן כלא רלוונטי.', 'not_assignable');
    if (doc.version !== json.version) return fail(409, 'עובדת אחרת עדכנה את המסמך. רעננו ונסו שוב.', 'conflict');
    Object.assign(doc, { status: doc.channel === 'whatsapp' ? 'restricted' : 'needs_matching', explanation: '', dismiss_reason: null, version: doc.version + 1 });
    audit('document_restored', doc.id);
    save();
    return ok(documentDetail(doc));
  })],
  ['POST', /^\/documents\/([^/]+)\/reopen$/, (m, { json }) => withDoc(m[1], doc => {
    if (doc.status !== 'approved') return fail(409, 'המסמך לא אושר', 'not_approved');
    const req = db.requirements.find(r => r.id === doc.requirement_id);
    if (req) Object.assign(req, { status: 'received', version: req.version + 1 });
    Object.assign(doc, { status: 'review', version: doc.version + 1 });
    audit('document_reopened', doc.id, { reason: json.reason });
    save();
    return ok(documentDetail(doc));
  })],
  ['POST', /^\/intake\/([^/]+)\/acknowledge$/, m => {
    db.problems = db.problems.filter(p => p.id !== m[1]);
    save();
    return ok({ id: m[1], acknowledged_at: now() });
  }],
  ['POST', /^\/requirements\/([^/]+)\/client-request\/resolve$/, (m, { json }) => {
    const req = db.requirements.find(r => r.id === m[1]);
    if (!req) return fail(404, 'לא נמצא', 'not_found');
    if (!req.pending_client_request) return fail(409, 'אין פנייה פתוחה', 'no_request');
    Object.assign(req, { pending_client_request: null, version: req.version + 1, ...(json.note ? { reason: String(json.note).trim() } : {}) });
    audit('client_request_resolved', req.case_id);
    save();
    return ok(req);
  }],
  ['GET', /^\/history$/, (_m, { params }) => {
    const docId = params.get('document_id');
    const limit = Number(params.get('limit') ?? 50);
    const offset = Number(params.get('offset') ?? 0);
    const all = db.audit.filter(entry => !docId || entry.object_id === docId).map(historyEntry);
    return ok({ total: all.length, items: all.slice(offset, offset + limit) });
  }],
  ['GET', /^\/clients\/([^/]+)$/, m => {
    const c = clientOf(m[1]);
    if (!c) return fail(404, 'הלקוח לא נמצא', 'not_found');
    return ok({ client: clientSummary(c), cases: db.cases.filter(x => x.client_id === c.id).map(x => caseData(x.id)), contacts: db.contacts.filter(x => x.client_id === c.id) });
  }],
  ['POST', /^\/documents\/([^/]+)\/unassign$/, (m) => withDoc(m[1], doc => {
    freeRequirement(doc);
    Object.assign(doc, { status: 'needs_matching', case_id: null, requirement_id: null, client: null, version: doc.version + 1 });
    audit('document_unassigned', doc.id);
    save();
    return ok({ id: doc.id });
  })],

  ['GET', /^\/clients$/, (_m, { params }) => staffOnly() ?? ok(clientList(params))],
  ['POST', /^\/clients$/, (_m, { json }) => {
    if (db.clients.some(c => c.identifier === json.identifier)) return fail(409, 'כבר יש לקוח עם ת״ז או ח״פ כזה');
    const id = nextId('client');
    db.clients.push({ id, name: json.name, identifier: json.identifier, entity_type: json.entity_type, sector: json.sector, occupation: json.occupation, phone: json.phone, email: json.email, license: json.license, version: 1 });
    const caseId = `${id}-${json.year}`;
    db.cases.push({ id: caseId, client_id: id, year: json.year, version: 1, closed: false, profit_agorot: null, profit_source: '' });
    for (const kind of json.requirements as string[]) db.requirements.push({ id: nextId('req'), case_id: caseId, kind, label: LABELS[kind], issuer: '', status: 'missing', reason: '', document_id: null, version: 1, owner_identifier: json.identifier, pending_client_request: null });
    if (json.enroll_contact) db.contacts.push({ id: nextId('contact'), name: json.name, phone: json.phone || null, email: json.email || null, active: true, client_id: id, can_view_documents: true, created_at: now() });
    audit('client_created', id);
    save();
    return ok(caseData(caseId));
  }],
  ['PATCH', /^\/clients\/([^/]+)$/, (m, { json }) => {
    const c = clientOf(m[1]);
    if (!c) return fail(404, 'הלקוח לא נמצא');
    if (c.version !== json.version) return fail(409, 'הפרטים השתנו בינתיים. רעננו ונסו שוב.', 'conflict');
    Object.assign(c, { ...json, version: c.version + 1 });
    audit('client_updated', c.id);
    save();
    return ok(c);
  }],
  ['POST', /^\/clients\/([^/]+)\/cases$/, (m, { json }) => {
    const caseId = `${m[1]}-${json.year}`;
    if (db.cases.some(c => c.id === caseId)) return fail(409, 'כבר יש תיק לשנה הזו', 'exists');
    db.cases.push({ id: caseId, client_id: m[1], year: json.year, version: 1, closed: false, profit_agorot: null, profit_source: '' });
    const source = json.copy_from_year ? db.requirements.filter(r => r.case_id === `${m[1]}-${json.copy_from_year}`) : [];
    for (const r of source) db.requirements.push({ ...r, id: nextId('req'), case_id: caseId, status: 'missing', reason: '', document_id: null, version: 1, pending_client_request: null });
    audit('case_opened', caseId);
    save();
    return ok(caseData(caseId));
  }],
  ['GET', /^\/clients\/([^/]+)\/contacts$/, m => ok(db.contacts.filter(c => c.client_id === m[1]))],
  ['POST', /^\/clients\/([^/]+)\/contacts$/, (m, { json }) => {
    const contact = { id: nextId('contact'), name: json.name, phone: json.phone ?? null, email: json.email ?? null, active: true, client_id: m[1], can_view_documents: json.can_view_documents, created_at: now() };
    db.contacts.push(contact);
    audit('contact_added', contact.id, { client_id: m[1] });
    save();
    return ok(contact);
  }],
  ['PATCH', /^\/contacts\/([^/]+)$/, (m, { json }) => {
    const contact = db.contacts.find(c => c.id === m[1]);
    if (!contact) return fail(404, 'איש הקשר לא נמצא');
    Object.assign(contact, json);
    save();
    return ok(contact);
  }],

  ['GET', /^\/connections$/, () => ok(connections())],
  ['GET', /^\/audit$/, () => staffOnly() ?? ok(db.audit.slice(0, 100))],
  ['GET', /^\/staff-users$/, () => ok(db.users.map(({ password: _p, ...user }) => user))],
  ['POST', /^\/staff-users$/, (_m, { json }) => {
    const user = { id: nextId('u'), username: json.username, display_name: json.display_name, role: json.role, active: true, must_change_password: true, mfa_enabled: false, last_login_at: null, created_at: now(), password: json.password };
    db.users.push(user);
    save();
    const { password: _p, ...shown } = user;
    return ok(shown);
  }],
  ['PATCH', /^\/staff-users\/([^/]+)$/, (m, { json }) => {
    const user = db.users.find(u => u.id === m[1]);
    if (!user) return fail(404, 'המשתמש לא נמצא');
    const { new_password: password, ...rest } = json;
    Object.assign(user, rest, password ? { password, must_change_password: true } : {});
    save();
    const { password: _p, ...shown } = user;
    return ok(shown);
  }],

  ['POST', /^\/imports\/preview$/, (_m, { form }) => {
    const file = form?.get('file') as File | null;
    const workbook = Boolean(file?.name.toLowerCase().endsWith('.xlsx'));
    const sheets = workbook ? ['לקוחות 2024', 'לקוחות 2025', 'הערות'] : [];
    const sheet = workbook ? String(form?.get('sheet') || 'לקוחות 2025') : null;
    const rejected = sheet === 'הערות' ? [] : [
      { row: 7, reason_code: 'bad_check_digit' }, { row: 12, reason_code: 'missing_name' },
      { row: 15, reason_code: 'duplicate' }, { row: 21, reason_code: 'formula' }, { row: 30, reason_code: 'something_new' },
    ];
    return ok({ id: 'import-1', status: 'preview', diff: { added: [{ identifier: '000000034', name: 'לקוח מיובא · דוגמה' }], changed: [{ identifier: '000000002', name: 'נועם כהן-לוי · דוגמה' }], absent: [{ identifier: '000000006', name: 'גלעד הדגמה · דוגמה' }], unchanged: 4, baseline: 'x' }, rejected, sheets, sheet });
  }],
  // v0.3 (spec §6): analytics and staff notes, in the wire shapes the screens expect.
  ['GET', /^\/analytics\/summary$/, (_m, { params }) => staffOnly() ?? ok(learningSummary(params))],
  ['GET', /^\/analytics\/documents$/, (_m, { params }) => staffOnly() ?? ok(learningDocuments(params))],
  ['GET', /^\/notes$/, () => staffOnly() ?? ok(loadNotes())],
  ['POST', /^\/notes$/, (_m, { json }) => {
    const list = loadNotes();
    const note = { id: nextId('note'), document_id: json.document_id ?? null, text: String(json.text ?? '').slice(0, 2000), actor_id: me?.actor_id ?? 'test-employee-1', at: now(), status: 'open' };
    saveNotes([note, ...list]);
    save();
    return ok(note);
  }],
  ['PATCH', /^\/notes\/([^/]+)$/, (m, { json }) => {
    const list = loadNotes();
    const note = list.find(item => item.id === m[1]);
    if (!note) return fail(404, 'הדיווח לא נמצא', 'not_found');
    note.status = json.status === 'closed' ? 'closed' : 'open';
    saveNotes(list);
    return ok(note);
  }],
  ['POST', /^\/imports\/([^/]+)\/apply$/, m => ok({ id: m[1], status: 'applied', absent_clients_deleted: false })],
  ['GET', /^\/packets$/, () => ok(db.packets)],
  ['POST', /^\/cases\/([^/]+)\/packets$/, m => {
    const data = caseData(m[1]);
    if (data.approved < data.total) return fail(409, 'כל הדרישות חייבות להיבדק ולאושר לפני הכנת חבילה');
    const packet: T.Packet = { id: nextId('packet'), case_id: m[1], status: 'prepared', payload: { year: data.year, case_version: data.version, fields: [] }, digest: 'mock' };
    db.packets.push(packet);
    save();
    return ok(packet);
  }],
  ['POST', /^\/packets\/([^/]+)$/, (m, { json }) => {
    const packet = db.packets.find(p => p.id === m[1])!;
    packet.status = json.action === 'approve' ? 'approved' : json.lose_response ? 'unknown_outcome' : 'verified';
    save();
    return ok(packet);
  }],
  ['GET', /^\/test\/fixtures$/, () => ok(FIXTURES)],
  ['POST', /^\/test\/whatsapp$/, (_m, { params }) => {
    const form = new FormData();
    form.append('file', new File([new Uint8Array(10)], `${params.get('fixture')}.pdf`, { type: 'application/pdf' }));
    form.append('upload_id', 'wa-' + Date.now());
    form.append('sender', String(params.get('sender')));
    const stored = storeUpload(form, 'whatsapp', 'whatsapp', 'test', null);
    return ok({ document: stored.document, duplicate: false, simulated: true });
  }],
  ['POST', /^\/test\/process-jobs$/, () => ok({ processed: 0 })],
];

// ---------- v0.3: analytics and notes ----------

interface MockNote { id: string; document_id: string | null; text: string; actor_id: string; at: number; status: string }
const NOTES_KEY = 'tik-mock-notes-v3';

function loadNotes(): MockNote[] {
  const saved = sessionStorage.getItem(NOTES_KEY);
  if (saved) return JSON.parse(saved) as MockNote[];
  const docs = db.documents;
  return [
    { id: 'note-seed-1', document_id: docs[0]?.id ?? null, text: 'שויך ללקוח הלא נכון. זה של בת הזוג.', actor_id: 'test-employee-2', at: now() - 3600, status: 'open' },
    { id: 'note-seed-2', document_id: null, text: 'הכפתור של ההעלאה לא הגיב בפעם הראשונה.', actor_id: 'test-employee-1', at: now() - 26 * 3600, status: 'open' },
    { id: 'note-seed-3', document_id: docs[1]?.id ?? null, text: 'דווח על בעיה בלי פירוט.', actor_id: 'test-employee-2', at: now() - 4 * 86400, status: 'closed' },
  ];
}

function saveNotes(list: MockNote[]) {
  sessionStorage.setItem(NOTES_KEY, JSON.stringify(list));
}

/** `localStorage['tik-mock-learning'] = 'empty'` shows the empty state. */
function learningSummary(params: URLSearchParams) {
  if (localStorage.getItem('tik-mock-learning') === 'empty') {
    return { documents: 0, auto_filed: 0, held: 0, failed: 0, by_decision: [], by_error: [], reader: { calls: 0, by_outcome: {}, tokens_in: 0, tokens_out: 0, avoided: 0 }, judge: { pass: 0, hold: 0, by_check: [] }, corrections: { total: 0, by_category: {}, by_kind: [] }, timings: { p50_ms: null, p95_ms: null } };
  }
  const scale = params.get('from') ? (now() - Number(params.get('from')) < 8 * 86400 ? 0.3 : 1) : 1.6;
  const k = (value: number) => Math.round(value * scale);
  return {
    documents: k(184), auto_filed: k(121), held: k(57), failed: k(6),
    by_decision: [
      { code: 'auto_filed', count: k(121) }, { code: 'owner_unknown', count: k(19) }, { code: 'whatsapp_restricted', count: k(11) },
      { code: 'year_unknown', count: k(8) }, { code: 'several_lines', count: k(7) }, { code: 'model_disagrees', count: k(5) },
      { code: 'slot_taken', count: k(4) }, { code: 'brand_new_code', count: k(3) },
    ],
    by_error: [
      { stage: 'ocr', type: 'TimeoutError', count: k(3) }, { stage: 'analysis', type: 'ValueError', count: k(2) }, { stage: 'mystery_stage', type: 'KeyError', count: k(1) },
    ],
    reader: { calls: k(41), by_outcome: { ok: k(35), timeout: k(3), invalid_reply: k(2), weird_outcome: k(1) }, tokens_in: k(612000), tokens_out: k(18400), avoided: k(143) },
    judge: { pass: k(121), hold: k(22), by_check: [{ code: 'year_plausible', failed: k(9) }, { code: 'second_person_id', failed: k(6) }, { code: 'issuer_consistent', failed: k(4) }, { code: 'duplicate_hash', failed: k(3) }] },
    corrections: {
      total: k(31),
      by_category: { none: k(12), wrong_owner: k(7), wrong_kind: k(5), wrong_line: k(4), missed: k(2), should_not_file: k(1) },
      by_kind: [{ kind: '106', total: k(48), wrong: k(6) }, { kind: '867', total: k(22), wrong: k(4) }, { kind: 'provident', total: k(19), wrong: k(3) }, { kind: 'unknown_kind_code', total: k(5), wrong: k(1) }],
    },
    timings: { p50_ms: 2400, p95_ms: 14100 },
  };
}

function learningDocuments(params: URLSearchParams) {
  const filter = params.get('filter') ?? 'held';
  const offset = Number(params.get('cursor') ?? 0);
  const limit = Number(params.get('limit') ?? 25);
  const decisions = ['owner_unknown', 'year_unknown', 'several_lines', 'model_disagrees', 'whatsapp_restricted', 'brand_new_code'];
  const outcomes = ['ok', 'ok', 'timeout', 'invalid_reply'];
  const categories = ['wrong_owner', 'wrong_kind', 'wrong_line', 'missed', 'should_not_file'];
  const channels = ['email', 'whatsapp', 'portal', 'paper'];
  const docs = db.documents;
  const total = filter === 'failed' ? 0 : 30;
  const rows = Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, i) => {
    const index = offset + i;
    return {
      document_id: docs[index % docs.length].id,
      received_at: now() - index * 5400,
      channel: channels[index % channels.length],
      decision_code: filter === 'corrected' && index % 3 === 0 ? 'auto_filed' : decisions[index % decisions.length],
      judge_verdict: index % 4 === 0 ? 'pass' : 'hold',
      reader_outcome: filter === 'reader_used' ? outcomes[index % outcomes.length] : null,
      category: filter === 'corrected' ? categories[index % categories.length] : null,
    };
  });
  return { items: rows, next_cursor: offset + limit < total ? String(offset + limit) : null };
}

function withDoc(id: string, work: (doc: MockDocument) => Reply): Reply {
  const denied = staffOnly();
  if (denied) return denied;
  const doc = db.documents.find(d => d.id === id);
  return doc ? work(doc) : fail(404, 'המסמך לא נמצא');
}

function connections(): T.Connection[] {
  return [
    { id: 'email', label: 'מייל', state: 'connected', detail: 'תיבת המייל office-docs@example.invalid נבדקת כל דקה. קבצים מצורפים נכנסים לדואר הנכנס.', last_success_at: now() - 50, last_error: null, counts: { today: 4, week: 19 }, technical: { detail: 'IMAP imap.example.invalid:993, folder INBOX, poll 60 s', last_error: null } },
    { id: 'whatsapp', label: 'וואטסאפ', state: 'manual_only', detail: 'מספר הוואטסאפ העסקי עוד לא מחובר. מסמכים מוואטסאפ מוסיפים דרך "הוספת מסמכים".', last_success_at: null, last_error: null, counts: {} },
    { id: 'analysis', label: 'קריאת מסמכים', state: 'connected', detail: 'המסמכים נקראים בשרת של המשרד, כולל סריקות בעברית.', last_success_at: now() - 120, last_error: null, counts: { today: 6 } },
    { id: 'liram', label: 'לירם', state: 'simulator', detail: 'אין חיבור ללירם. יש רק כלי בדיקה שמדמה העברה.', last_success_at: null, last_error: null, counts: {} },
    { id: 'storage', label: 'שמירת מסמכים', state: 'connected', detail: 'המקורות נשמרים בשרת, עם גיבוי לילי.', last_success_at: now() - 3 * 3600, last_error: null, counts: { today: 6, week: db.documents.length } },
    { id: 'scanner', label: 'בדיקת וירוסים', state: 'off', detail: 'סריקת וירוסים לא מוגדרת', last_success_at: null, last_error: null, counts: {} },
  ];
}

export function handle(method: string, path: string, json: unknown, form: FormData | undefined): Reply {
  const [pathname, search = ''] = path.split('?');
  const params = new URLSearchParams(search);
  for (const [verb, pattern, handler] of routes) {
    if (verb !== method) continue;
    const match = pathname.match(pattern);
    if (match) return handler(match, { json: json ?? {}, form, params });
  }
  return fail(404, 'Not Found');
}

// ---------- page pictures for the viewer ----------

function escapeXml(text: string): string {
  return text.replace(/[<>&"]/g, ch => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[ch]!);
}

/** A sketch of a page so the viewer has something to show. */
export function pagePicture(path: string): string {
  const match = path.match(/^\/documents\/([^/?]+)\/(preview|content)(?:\?page=(\d+))?/);
  const doc = match ? db.documents.find(d => d.id === match[1]) : undefined;
  const page = Number(match?.[3] ?? 1);
  const title = doc?.kind_label ?? doc?.suggestion?.kind_label ?? 'מסמך';
  const owner = doc?.client?.identifier ?? doc?.suggestion?.owner_identifier ?? '—';
  const year = doc?.year ?? doc?.suggestion?.year ?? '';
  const lines = Array.from({ length: 14 }, (_, i) => `<rect x="70" y="${300 + i * 34}" width="${460 - (i % 3) * 90}" height="10" rx="5" fill="#dfe4e2"/>`).join('');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="1060" viewBox="0 0 600 800">
<rect width="600" height="800" fill="#fff"/>
<rect x="40" y="40" width="520" height="34" fill="#fdf3dc"/>
<text x="300" y="63" font-family="Heebo, Arial" font-size="14" text-anchor="middle" fill="#7f5300">מסמך סינתטי לבדיקה — אינו טופס תקף</text>
<text x="530" y="130" font-family="Heebo, Arial" font-size="30" font-weight="700" text-anchor="end" fill="#18262b">${escapeXml(title)}</text>
<text x="530" y="170" font-family="Heebo, Arial" font-size="16" text-anchor="end" fill="#3c4d53">שנת המס ${year}</text>
<text x="530" y="200" font-family="Heebo, Arial" font-size="16" text-anchor="end" fill="#3c4d53">מספר זהות: ${owner}</text>
<text x="530" y="230" font-family="Heebo, Arial" font-size="16" text-anchor="end" fill="#3c4d53">שם המעסיק: EMPLOYER-A</text>
<line x1="70" y1="260" x2="530" y2="260" stroke="#bfc9c5"/>
${lines}
<text x="300" y="770" font-family="Heebo, Arial" font-size="13" text-anchor="middle" fill="#5a6a70">עמוד ${page} מתוך ${doc?.pages ?? 1}</text>
</svg>`;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}
