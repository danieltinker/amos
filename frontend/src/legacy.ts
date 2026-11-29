// Fallbacks used only while the server is the v0.1 baseline, which does not have the v0.2
// endpoints yet. Each builds the v0.2 shape from the v0.1 endpoints. Phase B removes this file
// once /api/inbox, /api/clients, /api/documents/{id}, /api/connections and /api/config exist.
import { transport } from 'tik-transport';
import type * as T from './types';

async function getJson<R>(path: string): Promise<R> {
  const response = await transport.send({ method: 'GET', path, csrf: '' });
  if (response.status < 200 || response.status >= 300) throw new Error('baseline request failed: ' + path);
  return response.body as R;
}

/** A 404 from /api/config means the v0.1 test environment. */
export const BASELINE_CONFIG: T.AppConfig = {
  environment: 'test',
  product: 'תיק',
  version: '0.1.0',
  test_login: true,
  portal_enabled: true,
  mfa_required: false,
};

export const BASELINE_CONNECTIONS: T.Connection[] = [
  {
    id: 'email',
    label: 'מייל',
    state: 'manual_only',
    detail: 'תיבת המייל של המשרד עוד לא מחוברת. מסמכים שהגיעו במייל מוסיפים דרך "הוספת מסמכים".',
    last_success_at: null,
    last_error: null,
    counts: {},
  },
  {
    id: 'whatsapp',
    label: 'וואטסאפ',
    state: 'manual_only',
    detail: 'מספר הוואטסאפ העסקי עוד לא מחובר. מסמכים שהגיעו בוואטסאפ מוסיפים דרך "הוספת מסמכים".',
    last_success_at: null,
    last_error: null,
    counts: {},
  },
  {
    id: 'analysis',
    label: 'קריאת מסמכים',
    state: 'simulator',
    detail: 'בגרסה הזו המערכת מזהה רק את מסמכי הדוגמה. כל מסמך אחר מחכה לשיוך שלכם.',
    last_success_at: null,
    last_error: null,
    counts: {},
  },
  {
    id: 'liram',
    label: 'לירם',
    state: 'simulator',
    detail: 'אין חיבור ללירם. כלי הבדיקה בהגדרות מדמים את ההעברה בלבד.',
    last_success_at: null,
    last_error: null,
    counts: {},
  },
  {
    id: 'storage',
    label: 'שמירת מסמכים',
    state: 'connected',
    detail: 'המסמכים נשמרים בשרת בסביבת הבדיקה.',
    last_success_at: null,
    last_error: null,
    counts: {},
  },
];

export function catalogDetailsFrom(labels: T.Catalog): T.CatalogEntry[] {
  return Object.entries(labels).map(([id, label]) => ({ id, label, group: '', hint: '' }));
}

const TAB_STATUSES: Record<T.InboxTab, T.DocumentStatus[]> = {
  todo: ['queued', 'needs_matching', 'restricted'],
  review: ['review', 'needs_completion'],
  done: ['approved', 'dismissed', 'superseded'],
};

function tabOf(status: T.DocumentStatus): T.InboxTab {
  if (TAB_STATUSES.todo.includes(status)) return 'todo';
  if (TAB_STATUSES.review.includes(status)) return 'review';
  return 'done';
}

function channelFrom(source: T.DocumentSource): T.Channel {
  if (source === 'portal') return 'portal';
  if (source === 'whatsapp') return 'whatsapp';
  if (source === 'email') return 'email';
  return 'paper';
}

function entryFrom(source: T.DocumentSource): T.DocumentEntry {
  if (source === 'portal') return 'portal';
  if (source === 'whatsapp') return 'test';
  return 'manual';
}

function proposalOf(doc: T.CaseDocument): Partial<T.Proposal> {
  return (doc.proposal ?? {}) as Partial<T.Proposal>;
}

/** A suggestion from the fixture proposal, the way §6.4 would phrase it. Baseline only. */
function suggestionFor(doc: T.CaseDocument, cases: T.CaseData[], labels: T.Catalog): T.Suggestion | null {
  const proposal = proposalOf(doc);
  if (!proposal.kind || !proposal.owner_identifier) return null;
  const owner = cases.find(item => item.client?.identifier === proposal.owner_identifier)?.client;
  if (!owner) return null;
  const ownCase = cases.find(item => item.client_id === owner.id && item.year === proposal.year);
  const requirement = ownCase?.requirements.find(
    r => r.kind === proposal.kind && r.owner_identifier === proposal.owner_identifier,
  );
  const action: T.SuggestionAction = !ownCase ? 'open_case' : requirement ? 'assign' : 'add_requirement';
  const reasons = [`ת״ז ${proposal.owner_identifier} מופיעה במסמך`, `זוהה כ${labels[proposal.kind] ?? 'מסמך'}`];
  if (proposal.year) reasons.push(`שנת המס ${proposal.year} מופיעה במסמך`);
  return {
    action,
    confidence: proposal.year ? 'high' : 'medium',
    client: { id: owner.id, name: owner.name, identifier: owner.identifier },
    case_id: ownCase?.id ?? null,
    requirement_id: requirement?.id ?? null,
    kind: proposal.kind,
    kind_label: labels[proposal.kind] ?? null,
    year: proposal.year ?? null,
    owner_identifier: proposal.owner_identifier,
    reasons,
  };
}

function itemFrom(doc: T.CaseDocument, cases: T.CaseData[], labels: T.Catalog): T.InboxItem {
  const proposal = proposalOf(doc);
  const ownCase = cases.find(item => item.id === doc.case_id);
  const requirement = ownCase?.requirements.find(r => r.id === doc.requirement_id);
  const client = ownCase?.client;
  const kind = requirement?.kind ?? proposal.kind ?? null;
  return {
    id: doc.id,
    filename: doc.filename,
    pages: doc.pages,
    mime: doc.mime,
    status: doc.status,
    version: doc.version,
    channel: channelFrom(doc.source),
    source: doc.source,
    entry: entryFrom(doc.source),
    sender: '',
    sender_label: doc.source === 'portal' && client ? client.name : '',
    created_at: doc.created_at,
    kind,
    kind_label: kind ? labels[kind] ?? null : null,
    year: ownCase?.year ?? proposal.year ?? null,
    client: client ? { id: client.id, name: client.name, identifier: client.identifier } : null,
    case_id: doc.case_id,
    requirement_id: doc.requirement_id,
    requirement_label: requirement?.label ?? null,
    assigned_by: doc.requirement_id && doc.status === 'review' ? 'auto' : '',
    suggestion: doc.case_id ? null : suggestionFor(doc, cases, labels),
    explanation: doc.explanation,
    meta: {},
  };
}

async function baselineData() {
  const [docs, cases, labels] = await Promise.all([
    getJson<T.CaseDocument[]>('/documents'),
    getJson<T.CaseData[]>('/cases'),
    getJson<T.Catalog>('/catalog'),
  ]);
  return { docs, cases, labels };
}

export async function inbox(params: T.InboxQuery): Promise<T.InboxResponse> {
  const { docs, cases, labels } = await baselineData();
  const counts: T.InboxCounts = { todo: 0, review: 0, done: 0, problems: 0 };
  for (const doc of docs) counts[tabOf(doc.status)] += 1;
  const needle = (params.q ?? '').trim();
  const items = docs
    .filter(doc => tabOf(doc.status) === params.tab)
    .map(doc => itemFrom(doc, cases, labels))
    .filter(item => !params.channel || item.channel === params.channel)
    .filter(item => !needle || [item.filename, item.client?.name, item.client?.identifier].join(' ').includes(needle));
  return { counts, items, problems: [] };
}

export async function documentDetail(id: string): Promise<T.DocumentDetail> {
  const { docs, cases, labels } = await baselineData();
  const doc = docs.find(item => item.id === id);
  if (!doc) throw new Error('document not found');
  const audit = await getJson<T.AuditEntry[]>('/audit').catch(() => [] as T.AuditEntry[]);
  return {
    ...itemFrom(doc, cases, labels),
    proposal: doc.proposal ?? {},
    analysis: {},
    sha256: doc.sha256 ?? '',
    byte_count: doc.byte_count ?? 0,
    supersedes: doc.supersedes ?? null,
    history: audit.filter(entry => entry.object_id === id),
  };
}

export async function clientList(params: { q?: string; year?: number }): Promise<T.ClientList> {
  const cases = await getJson<T.CaseData[]>('/cases');
  const byClient = new Map<string, T.ClientListItem>();
  for (const item of cases) {
    const client = item.client;
    if (!client) continue;
    const entry = byClient.get(client.id) ?? { ...client, cases: [] };
    entry.cases.push({
      id: item.id,
      year: item.year,
      missing: item.missing,
      received: item.received,
      approved: item.approved,
      total: item.total,
      closed: item.closed,
    });
    byClient.set(client.id, entry);
  }
  const needle = (params.q ?? '').trim().toLowerCase();
  const items = [...byClient.values()]
    .filter(c => !params.year || c.cases.some(x => x.year === params.year))
    .filter(c => !needle || [c.name, c.identifier, c.phone, c.email].join(' ').toLowerCase().includes(needle))
    .sort((a, b) => a.name.localeCompare(b.name, 'he'));
  return { total: items.length, items };
}
