// Typed client for the Tik API: the v0.1 endpoints that exist today and the v0.2 contract
// (docs/plan/V0_2_SPEC.md §7). Pages call these functions only; they never call fetch.
import { transport } from 'tik-transport';
import type { TransportRequest } from './transport/types';
import type * as T from './types';
import * as legacy from './legacy';

let csrfToken = '';

export function setCsrf(token: string): void {
  csrfToken = token;
}

export const transportKind = transport.kind;

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }

  get missingEndpoint(): boolean {
    return this.status === 404 || this.status === 405;
  }
}

const GENERIC_MESSAGES: Record<number, string> = {
  0: 'אין חיבור לשרת. בדקו את החיבור לאינטרנט ונסו שוב.',
  401: 'צריך להיכנס מחדש.',
  403: 'אין הרשאה לפעולה הזו.',
  404: 'לא מצאנו את מה שחיפשתם.',
  413: 'הקובץ גדול מדי.',
  422: 'בדקו את הפרטים שמילאתם ונסו שוב.',
  429: 'יותר מדי ניסיונות. המתינו כמה דקות ונסו שוב.',
};

function errorFrom(status: number, body: unknown): ApiError {
  const detail = (body as T.ApiErrorBody | null)?.detail;
  const fallback = GENERIC_MESSAGES[status] ?? 'משהו השתבש. נסו שוב בעוד רגע.';
  if (typeof detail === 'string') return new ApiError(status, '', detail || fallback);
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const shaped = detail as { code?: string; message?: string };
    return new ApiError(status, shaped.code ?? '', shaped.message || fallback);
  }
  return new ApiError(status, '', fallback);
}

async function call<R>(request: Omit<TransportRequest, 'csrf'>): Promise<R> {
  const response = await transport.send({ ...request, csrf: csrfToken });
  if (response.status >= 200 && response.status < 300) return response.body as R;
  throw errorFrom(response.status, response.body);
}

const get = <R>(path: string) => call<R>({ method: 'GET', path });
const post = <R>(path: string, json?: unknown) => call<R>({ method: 'POST', path, json });
const patch = <R>(path: string, json: unknown) => call<R>({ method: 'PATCH', path, json });

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  }
  const text = search.toString();
  return text ? '?' + text : '';
}

/** Run a v0.2 call; when the server is still the v0.1 baseline (404), use the fallback. */
async function withFallback<R>(work: () => Promise<R>, fallback: () => Promise<R>): Promise<R> {
  try {
    return await work();
  } catch (error) {
    if (error instanceof ApiError && error.missingEndpoint && error.code === '') return fallback();
    throw error;
  }
}

export function assetUrl(path: string): string {
  return transport.assetUrl(path);
}

// ---------- session ----------

export const session = {
  config: () => withFallback(() => get<T.AppConfig>('/config'), async () => legacy.BASELINE_CONFIG),
  me: () => get<T.Me>('/me'),
  logout: () => post<{ ok: boolean }>('/auth/logout'),
  staffLogin: (username: string, password: string, code?: string) =>
    post<T.StaffLoginResponse>('/auth/staff-login', { username, password, ...(code ? { code } : {}) }),
  testLogin: (employee: number) => post<T.TestLoginResponse>('/test/staff-login' + query({ employee })),
  requestCode: (phone: string) => post<T.CodeRequestResponse>('/auth/request-code', { phone }),
  verifyCode: (challengeId: string, code: string) =>
    post<T.VerifyResponse>('/auth/verify', { challenge_id: challengeId, code }),
  changePassword: (current: string, next: string) =>
    post<{ ok: boolean }>('/auth/staff/password', { current, new: next }),
  mfaSetup: () => post<T.MfaSetup>('/auth/staff/mfa/setup'),
  mfaEnable: (code: string) => post<{ ok: boolean }>('/auth/staff/mfa/enable', { code }),
  mfaDisable: (password: string, code: string) =>
    post<{ ok: boolean }>('/auth/staff/mfa/disable', { password, code }),
};

export const staffUsers = {
  list: () => get<T.StaffUser[]>('/staff-users'),
  create: (user: T.NewStaffUser) => post<T.StaffUser>('/staff-users', user),
  update: (id: string, changes: T.StaffUserPatch) => patch<T.StaffUser>('/staff-users/' + id, changes),
};

// ---------- catalog ----------

export const catalog = {
  labels: () => get<T.Catalog>('/catalog'),
  details: () =>
    withFallback(
      () => get<T.CatalogEntry[]>('/catalog/details'),
      async () => legacy.catalogDetailsFrom(await get<T.Catalog>('/catalog')),
    ),
};

// ---------- cases (v0.1) ----------

export const cases = {
  list: (year?: number) => get<T.CaseData[]>('/cases' + query({ year })),
  get: (caseId: string) => get<T.CaseData>('/cases/' + caseId),
  addRequirement: (caseId: string, request: T.NewRequirementRequest) =>
    post<T.CaseData>(`/cases/${caseId}/requirements`, request),
  notRequired: (requirementId: string, version: number, reason: string) =>
    post<{ ok: boolean; pending_office_review: boolean }>(`/requirements/${requirementId}/not-required`, {
      version,
      reason,
    }),
  upload: (caseId: string, file: File | Blob, uploadId: string, filename?: string, onProgress?: (p: number) => void) => {
    const form = new FormData();
    form.append('file', file, filename ?? (file instanceof File ? file.name : 'document'));
    form.append('upload_id', uploadId);
    return call<T.UploadResponse>({ method: 'POST', path: `/cases/${caseId}/uploads`, form, onProgress });
  },
};

// ---------- documents ----------

export const documents = {
  listAll: () => get<T.CaseDocument[]>('/documents'),
  detail: (id: string) => withFallback(() => get<T.DocumentDetail>('/documents/' + id), () => legacy.documentDetail(id)),
  contentUrl: (id: string) => assetUrl(`/documents/${id}/content`),
  previewUrl: (id: string, page: number) => assetUrl(`/documents/${id}/preview` + query({ page })),
  review: (id: string, request: T.ReviewRequest) => post<T.CaseDocument>(`/documents/${id}/review`, request),
  assign: (id: string, request: T.AssignRequest) => post<T.AssignResponse>(`/documents/${id}/assign`, request),
  unassign: (id: string, version: number) => post<T.CaseDocument>(`/documents/${id}/unassign`, { version }),
  dismiss: (id: string, version: number, reason: string) =>
    post<T.CaseDocument>(`/documents/${id}/dismiss`, { version, reason }),
  reanalyze: (id: string, version: number) => post<T.CaseDocument>(`/documents/${id}/reanalyze`, { version }),
};

// ---------- intake and inbox ----------

export interface IntakeUpload {
  file: File;
  uploadId: string;
  channel: T.ManualChannel;
  sender?: string;
  clientId?: string;
  year?: number;
  onProgress?: (percent: number) => void;
}

export const intake = {
  inbox: (params: T.InboxQuery) =>
    withFallback(() => get<T.InboxResponse>('/inbox' + query({ ...params })), () => legacy.inbox(params)),
  upload: (upload: IntakeUpload) => withFallback(() => intakeUpload(upload), () => uploadIntoCaseFallback(upload)),
  emailFile: (file: File, uploadId: string, onProgress?: (p: number) => void) => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('upload_id', uploadId);
    return call<T.EmailFileResponse>({ method: 'POST', path: '/intake/email-file', form, onProgress });
  },
};

function intakeUpload(upload: IntakeUpload): Promise<T.UploadResponse> {
  const form = new FormData();
  form.append('file', upload.file, upload.file.name);
  form.append('upload_id', upload.uploadId);
  form.append('channel', upload.channel);
  if (upload.sender) form.append('sender', upload.sender);
  if (upload.clientId) form.append('client_id', upload.clientId);
  if (upload.year) form.append('year', String(upload.year));
  return call<T.UploadResponse>({ method: 'POST', path: '/intake/uploads', form, onProgress: upload.onProgress });
}

/** Baseline server: no general inbox upload, but a known client and year can go straight into the case. */
async function uploadIntoCaseFallback(upload: IntakeUpload): Promise<T.UploadResponse> {
  const unsupported = new ApiError(404, 'baseline', 'בשרת הזה אפשר להוסיף מסמך רק כשבוחרים של מי הוא ולאיזו שנה.');
  if (!upload.clientId || !upload.year) throw unsupported;
  const yearCases = await get<T.CaseData[]>('/cases' + query({ year: upload.year }));
  const target = yearCases.find(item => item.client_id === upload.clientId);
  if (!target) throw new ApiError(404, 'baseline', `ללקוח הזה אין עדיין תיק לשנת ${upload.year}.`);
  return cases.upload(target.id, upload.file, upload.uploadId, upload.file.name, upload.onProgress);
}

// ---------- clients and contacts ----------

export const clients = {
  list: (params: { q?: string; year?: number; limit?: number; offset?: number } = {}) =>
    withFallback(() => get<T.ClientList>('/clients' + query(params)), () => legacy.clientList(params)),
  create: (request: T.NewClientRequest) => post<T.CaseData>('/clients', request),
  update: (id: string, changes: T.ClientPatch) => patch<T.ClientRecord>('/clients/' + id, changes),
  openCase: (id: string, request: T.NewCaseRequest) => post<T.CaseData>(`/clients/${id}/cases`, request),
  /** All cases of one client, newest year first. Built on `GET /api/cases` (there is no per-client endpoint). */
  cases: async (id: string) => {
    const all = await get<T.CaseData[]>('/cases');
    return all.filter(item => item.client_id === id).sort((a, b) => b.year - a.year);
  },
  contacts: (id: string) => withFallback(() => get<T.Contact[]>(`/clients/${id}/contacts`), async () => []),
  addContact: (id: string, request: T.NewContactRequest) => post<T.Contact>(`/clients/${id}/contacts`, request),
  updateContact: (contactId: string, changes: T.ContactPatch) => patch<T.Contact>('/contacts/' + contactId, changes),
};

// ---------- operations, history, tools ----------

export const operations = {
  connections: () => withFallback(() => get<T.Connection[]>('/connections'), async () => legacy.BASELINE_CONNECTIONS),
  history: () => get<T.AuditEntry[]>('/audit'),
  importPreview: (file: File, year: number) => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('year', String(year));
    return call<T.ImportBatch>({ method: 'POST', path: '/imports/preview', form });
  },
  importApply: (batchId: string) => post<T.ImportApplied>(`/imports/${batchId}/apply`),
};

export const simulator = {
  packets: () => get<T.Packet[]>('/packets'),
  prepare: (caseId: string) => post<T.Packet>(`/cases/${caseId}/packets`),
  act: (packetId: string, action: 'approve' | 'execute', loseResponse = false) =>
    post<T.Packet>('/packets/' + packetId, { action, lose_response: loseResponse }),
  fixtures: () => get<T.Fixture[]>('/test/fixtures'),
  fixtureBlob: async (id: string): Promise<Blob> => {
    const blob = await transport.blob('/test/fixtures/' + id);
    if (!blob) throw new ApiError(404, '', 'קובץ הדוגמה לא נמצא.');
    return blob;
  },
  whatsapp: (fixture: string, sender: string) =>
    post<{ document: T.CaseDocument; duplicate: boolean; simulated: boolean }>(
      '/test/whatsapp' + query({ fixture, sender, message_id: '' }),
    ),
  processJobs: () => post<{ processed: number }>('/test/process-jobs'),
};
