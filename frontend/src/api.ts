// Typed client for the Tik API: the v0.1 endpoints that exist today and the v0.2 contract
// (docs/plan/V0_2_SPEC.md §7). Pages call these functions only; they never call fetch.
import { transport } from 'tik-transport';
import type { TransportRequest } from './transport/types';
import type * as T from './types';

let csrfToken = '';

/** False when the server says trying again cannot help (wrong type, too large, empty). */
export function isRetriable(problem: unknown): boolean {
  if (!(problem instanceof ApiError)) return true;
  if (typeof problem.extra.retriable === 'boolean') return problem.extra.retriable;
  if (problem.code === 'storage_full' || problem.status === 507) return false;
  return problem.status === 0 || problem.status >= 500 || problem.status === 409;
}

export function setCsrf(token: string): void {
  csrfToken = token;
}

export const transportKind = transport.kind;

export class ApiError extends Error {
  status: number;
  code: string;
  /** Extra fields of a v0.2 error body, for example `options` of `choose_requirement`. */
  extra: Record<string, unknown>;

  constructor(status: number, code: string, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.extra = extra;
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

/** Who reads the error: office staff, or a client in the portal. Only changes whom to tell. */
let audience: 'staff' | 'client' = 'staff';
export function setErrorAudience(value: 'staff' | 'client'): void {
  audience = value;
}

/** The calm sentence for anything unexpected: our side, try again, whom to tell. */
export function troubleSentence(): string {
  return audience === 'client'
    ? 'משהו השתבש אצלנו. נסו שוב בעוד רגע, ואם זה חוזר — פנו למשרד בטלפון או בוואטסאפ.'
    : 'משהו השתבש אצלנו. נסו שוב בעוד רגע, ואם זה חוזר — ספרו למי שאחראי על המערכת במשרד.';
}

/** Only a Hebrew sentence from the server reaches the screen; "Internal Server Error" and the like never do. */
function readable(text: unknown): string {
  return typeof text === 'string' && /[\u0590-\u05FF]/.test(text) ? text.trim() : '';
}

function errorFrom(status: number, body: unknown): ApiError {
  const detail = (body as T.ApiErrorBody | null)?.detail;
  const fallback = GENERIC_MESSAGES[status] ?? troubleSentence();
  if (typeof detail === 'string') return new ApiError(status, '', readable(detail) || fallback);
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const shaped = detail as { code?: string; message?: string } & Record<string, unknown>;
    return new ApiError(status, shaped.code ?? '', readable(shaped.message) || fallback, shaped);
  }
  return new ApiError(status, '', fallback);
}

const FORCED_STEPS: T.ForcedStep[] = ['password_change_required', 'mfa_enrollment_required'];
let onForcedStep: (step: T.ForcedStep) => void = () => undefined;

/** The app registers here to switch to the one allowed screen when the server confines the session. */
export function whenForcedStep(handler: (step: T.ForcedStep) => void): void {
  onForcedStep = handler;
}

async function call<R>(request: Omit<TransportRequest, 'csrf'>): Promise<R> {
  const response = await transport.send({ ...request, csrf: csrfToken });
  if (response.status >= 200 && response.status < 300) return response.body as R;
  const error = errorFrom(response.status, response.body);
  if (response.status === 403 && FORCED_STEPS.includes(error.code as T.ForcedStep)) onForcedStep(error.code as T.ForcedStep);
  throw error;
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

export function assetUrl(path: string): string {
  return transport.assetUrl(path);
}

// ---------- session ----------

export const session = {
  config: () => get<T.AppConfig>('/config'),
  me: () => get<T.Me>('/me'),
  logout: () => post<{ ok: boolean }>('/auth/logout'),
  staffLogin: (username: string, password: string, code?: string) =>
    post<T.StaffLoginResponse>('/auth/staff-login', { username, password, ...(code ? { code } : {}) }),
  testLogin: (employee: number) => post<T.TestLoginResponse>('/test/staff-login' + query({ employee })),
  requestCode: (phone: string) => post<T.CodeRequestResponse>('/auth/request-code', { phone }),
  verifyCode: (challengeId: string, code: string) =>
    post<T.VerifyResponse>('/auth/verify', { challenge_id: challengeId, code }),
  changePassword: async (current: string, next: string) => {
    const result = await post<T.PasswordChanged>('/auth/staff/password', { current, new: next });
    if (result.csrf) setCsrf(result.csrf);
    return result;
  },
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
  details: () => get<T.CatalogEntry[]>('/catalog/details'),
};

// ---------- cases (v0.1) ----------

export const cases = {
  list: (year?: number) => get<T.CaseData[]>('/cases' + query({ year })),
  get: (caseId: string) => get<T.CaseData>('/cases/' + caseId),
  addRequirement: (caseId: string, request: T.NewRequirementRequest) =>
    post<T.CaseData>(`/cases/${caseId}/requirements`, request),
  resolveClientRequest: (requirementId: string, version: number, note?: string) =>
    post<T.Requirement>(`/requirements/${requirementId}/client-request/resolve`, { version, ...(note ? { note } : {}) }),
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
  detail: (id: string) => get<T.DocumentDetail>('/documents/' + id),
  contentUrl: (id: string) => assetUrl(`/documents/${id}/content`),
  previewUrl: (id: string, page: number) => assetUrl(`/documents/${id}/preview` + query({ page })),
  review: (id: string, request: T.ReviewRequest) => post<T.CaseDocument>(`/documents/${id}/review`, request),
  assign: (id: string, request: T.AssignRequest) => post<T.AssignResponse>(`/documents/${id}/assign`, request),
  unassign: (id: string, version: number, removeCreatedLine = false) =>
    post<T.DocumentDetail>(`/documents/${id}/unassign`, { version, ...(removeCreatedLine ? { remove_created_line: true } : {}) }),
  dismiss: (id: string, version: number, reason: string) =>
    post<T.DocumentDetail>(`/documents/${id}/dismiss`, { version, reason }),
  reanalyze: (id: string, version: number) => post<T.DocumentDetail>(`/documents/${id}/reanalyze`, { version }),
  restore: (id: string, version: number) => post<T.DocumentDetail>(`/documents/${id}/restore`, { version }),
  reopen: (id: string, version: number, reason: string) => post<T.DocumentDetail>(`/documents/${id}/reopen`, { version, reason }),
};

// ---------- intake and inbox ----------

export interface IntakeUpload {
  file: File;
  uploadId: string;
  channel: T.ManualChannel;
  sender?: string;
  clientId?: string;
  year?: number;
  requirementId?: string;
  onProgress?: (percent: number) => void;
}

export const intake = {
  inbox: (params: T.InboxQuery) => get<T.InboxResponse>('/inbox' + query({ ...params })),
  acknowledge: (intakeId: string) => post<{ id: string; acknowledged_at: number }>(`/intake/${intakeId}/acknowledge`),
  upload: (upload: IntakeUpload) => intakeUpload(upload),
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
  if (upload.requirementId) form.append('requirement_id', upload.requirementId);
  return call<T.UploadResponse>({ method: 'POST', path: '/intake/uploads', form, onProgress: upload.onProgress });
}


// ---------- clients and contacts ----------

export const clients = {
  list: (params: { q?: string; year?: number; limit?: number; offset?: number } = {}) =>
    get<T.ClientList>('/clients' + query(params)),
  get: (id: string) => get<T.ClientDetail>('/clients/' + encodeURIComponent(id)),
  create: (request: T.NewClientRequest) => post<T.CaseData>('/clients', request),
  update: (id: string, changes: T.ClientPatch) => patch<T.ClientRecord>('/clients/' + id, changes),
  openCase: (id: string, request: T.NewCaseRequest) => post<T.CaseData>(`/clients/${id}/cases`, request),
  contacts: (id: string) => get<T.Contact[]>(`/clients/${id}/contacts`),
  addContact: (id: string, request: T.NewContactRequest) => post<T.Contact>(`/clients/${id}/contacts`, request),
  updateContact: (contactId: string, changes: T.ContactPatch) => patch<T.Contact>('/contacts/' + contactId, changes),
};

// ---------- operations, history, tools ----------

export const operations = {
  connections: () => get<T.Connection[]>('/connections'),
  history: (params: { limit?: number; offset?: number; document_id?: string; client_id?: string } = {}) =>
    get<T.HistoryPage>('/history' + query(params)),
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

/** The same request path (CSRF, readable errors, forced steps) for the v0.3 module, `apiV03.ts`. */
export const raw = {
  get,
  post,
  patch,
  call,
  query,
  blob: (path: string) => transport.blob(path),
};
