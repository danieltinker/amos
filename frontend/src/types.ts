// Typed shapes of the Tik API. Existing v0.1 endpoints first, then the v0.2 contract
// (docs/plan/V0_2_SPEC.md §7). Field names follow the server exactly.

// ---------- session and configuration ----------

export type Environment = 'test' | 'staging' | 'production';
export type Role = 'staff' | 'client';

export interface AppConfig {
  environment: Environment;
  product: string;
  version: string;
  test_login: boolean;
  portal_enabled: boolean;
  mfa_required: boolean;
}

export interface Me {
  role: Role;
  actor_id: string;
  csrf: string;
  environment?: string;
  display_name?: string;
  is_admin?: boolean;
  must_change_password?: boolean;
  mfa_enabled?: boolean;
}

export interface StaffLoginResponse {
  role: 'staff';
  actor_id: string;
  display_name: string;
  csrf: string;
  is_admin: boolean;
  must_change_password?: boolean;
  mfa_enabled?: boolean;
}

export interface PasswordChanged {
  ok: boolean;
  csrf: string;
}

/** 403 codes that confine a staff session to one screen. */
export type ForcedStep = 'password_change_required' | 'mfa_enrollment_required';

export interface TestLoginResponse {
  role: 'staff';
  actor_id: string;
  csrf: string;
  test_only: true;
}

export interface CodeRequestResponse {
  challenge_id: string;
  message: string;
  test_outbox_code?: string;
  test_only?: boolean;
}

export interface VerifyResponse {
  role: 'client';
  csrf: string;
}

export interface MfaSetup {
  secret: string;
  otpauth_uri: string;
}

export type StaffRole = 'admin' | 'staff';

export interface StaffUser {
  id: string;
  username: string;
  display_name: string;
  role: StaffRole;
  active: boolean;
  must_change_password: boolean;
  mfa_enabled: boolean;
  last_login_at: number | null;
  created_at: number;
}

export interface NewStaffUser {
  username: string;
  display_name: string;
  role: StaffRole;
  password: string;
}

export interface StaffUserPatch {
  display_name?: string;
  role?: StaffRole;
  active?: boolean;
  new_password?: string;
  reset_mfa?: boolean;
}

// ---------- catalog ----------

export type KindId = string;
export type Catalog = Record<KindId, string>;

export interface CatalogEntry {
  id: KindId;
  label: string;
  group: string;
  hint: string;
}

// ---------- cases, requirements, documents (v0.1 shapes) ----------

export type RequirementStatus = 'missing' | 'received' | 'approved' | 'not_required' | 'needs_completion';

export type DocumentStatus =
  | 'queued'
  | 'needs_matching'
  | 'restricted'
  | 'review'
  | 'needs_completion'
  | 'approved'
  | 'superseded'
  | 'dismissed'
  /** Client view only: an own upload the office moved to another case. */
  | 'moved';

export type Channel = 'portal' | 'paper' | 'email' | 'whatsapp';
export type ManualChannel = 'paper' | 'email' | 'whatsapp';
export type DocumentSource = 'portal' | 'office' | 'whatsapp' | 'email';
export type DocumentEntry = 'portal' | 'manual' | 'connector' | 'test' | 'direct';

export interface ExtractedField {
  label: string;
  source_code: string | null;
  value: string | null;
  page: number;
  evidence: string;
  target_code?: string | null;
}

export interface Proposal {
  kind: KindId;
  year: number | null;
  owner_identifier: string | null;
  issuer: string | null;
  pages_covered: number[];
  complete: boolean;
  fields: ExtractedField[];
  provider: 'fixture' | 'claude' | 'manual' | 'local';
  warnings: string[];
  approved_fields?: ExtractedField[];
  reviewed_by?: string;
  reviewed_at?: number;
}

export interface Requirement {
  id: string;
  kind: KindId;
  label: string;
  issuer: string;
  status: RequirementStatus;
  reason: string;
  document_id: string | null;
  version: number;
  owner_identifier?: string;
  /** Set when the client wrote that they do not have the document, until staff answer. */
  pending_client_request?: { text: string; at: number } | null;
}

export interface CaseDocument {
  id: string;
  case_id: string | null;
  filename: string;
  mime: string;
  pages: number;
  source: DocumentSource;
  status: DocumentStatus;
  requirement_id: string | null;
  version: number;
  created_at: number;
  explanation: string;
  proposal?: Proposal | Record<string, never>;
  sha256?: string;
  byte_count?: number;
  supersedes?: string | null;
}

export type EntityType = 'person' | 'business' | 'couple' | 'partnership' | 'company';
export type Sector = 'services' | 'shop' | 'other';

export interface ClientRecord {
  id: string;
  name: string;
  identifier: string;
  entity_type: EntityType;
  sector: Sector;
  occupation: string;
  phone: string;
  email: string;
  license: string;
  version: number;
  sector_label?: string;
  /** A couple's file: the second person's ID number and name (both optional). */
  partner_identifier?: string | null;
  partner_name?: string | null;
}

export interface ProfitSuggestion {
  kind: KindId;
  label: string;
}

/** `GET /api/cases` and `GET /api/cases/{id}`. Office-only fields are absent for a client session. */
export interface CaseData {
  id: string;
  client_id: string;
  name: string;
  year: number;
  version: number;
  closed: boolean;
  requirements: Requirement[];
  documents: CaseDocument[];
  missing: number;
  received: number;
  total: number;
  approved: number;
  profit_agorot?: number | null;
  profit_source?: string;
  suggestions?: ProfitSuggestion[];
  client?: ClientRecord;
}

export interface NewClientRequest {
  name: string;
  identifier: string;
  entity_type: EntityType;
  sector: Sector;
  occupation: string;
  phone: string;
  email: string;
  license: string;
  year: number;
  requirements: KindId[];
  enroll_contact?: boolean;
}

export interface NewRequirementRequest {
  kind: KindId;
  owner_identifier: string;
  issuer?: string;
  label?: string;
}

export interface UploadResponse {
  receipt_id: string;
  stored: boolean;
  duplicate: boolean;
  document: CaseDocument;
  message: string;
  /** Staff only: where the same file already is. */
  duplicate_of?: { document_id: string; status: DocumentStatus; client: { id: string; name: string } | null; year: number | null } | null;
}

export interface ReviewRequest {
  version: number;
  requirement_id: string;
  decision: 'approve' | 'request_completion';
  reason?: string;
  fields?: ExtractedField[] | null;
  override_reason?: string;
  confirm_complete?: boolean;
}

export interface AuditEntry {
  id: string;
  actor: string;
  action: string;
  object_id: string;
  details: Record<string, unknown>;
  time: number;
}

// ---------- import and Liram simulator (v0.1) ----------

export interface ImportRow {
  identifier: string;
  name: string;
  phone?: string;
  email?: string;
  partner_identifier?: string | null;
  partner_name?: string | null;
  /** In `changed`: the name the client has now. */
  current_name?: string;
  /** In `changed`: a staff member edited this name by hand, and applying replaces it. */
  staff_renamed?: boolean;
}

export interface ImportBatch {
  id: string;
  status: string;
  diff: {
    added: ImportRow[];
    changed: ImportRow[];
    absent: ImportRow[];
    unchanged: number;
    /** How many of `changed` replace a name staff edited by hand. */
    staff_renamed?: number;
    baseline: string;
  };
}

export interface ImportApplied {
  id: string;
  status: string;
  absent_clients_deleted: boolean;
}

export type PacketStatus = 'prepared' | 'approved' | 'stale' | 'verified' | 'unknown_outcome' | string;

export interface Packet {
  id: string;
  case_id: string;
  status: PacketStatus;
  payload: { year: number; case_version: number; fields: unknown[]; [key: string]: unknown };
  result?: unknown;
  digest: string;
}

export interface Fixture {
  id: string;
  filename: string;
  label: string;
}

// ---------- v0.2: inbox and documents ----------

export type SuggestionAction = 'assign' | 'add_requirement' | 'open_case' | 'choose_client' | 'new_client' | 'slot_taken';
export type Confidence = 'high' | 'medium' | 'low';

export interface ClientRef {
  id: string;
  name: string;
  identifier: string;
  /** Present only on a couple's file. */
  partner_identifier?: string | null;
}

export interface Suggestion {
  action: SuggestionAction;
  confidence: Confidence;
  client: ClientRef | null;
  case_id: string | null;
  requirement_id: string | null;
  kind: KindId | null;
  kind_label: string | null;
  year: number | null;
  owner_identifier: string | null;
  reasons: string[];
  /** Two or more requirements that could take the document; empty otherwise. */
  requirement_options?: RequirementOption[];
  /** The issuer the document names (employer, bank), when the analyzer found one. */
  document_issuer?: string | null;
  /** Clients whose ID number is in the document. */
  candidates?: ClientRef[];
  /** Weaker signals: who sent it, what staff marked, who owns a line, a name in the text. */
  hints?: { client: ClientRef; reason: 'sender' | 'staff_hint' | 'line_owner' | 'name_in_text' | string }[];
  /** Both people of a couple's file are named: the person chooses which of the two (W19). */
  both_people?: boolean;
  owners?: string[];
  /** The document already on the line, when `action == 'slot_taken'`. */
  existing?: { document_id: string; filename: string; status: DocumentStatus; created_at: number } | null;
}

export interface IdentityWarning {
  text: string;
  identifiers: { value: string; client: { id: string; name: string } | null }[];
  /** Who filed or approved anyway, and why. */
  override?: { reason: string; by?: string; by_name?: string; at?: string } | null;
  /** Older shapes. */
  reason?: string | null;
  override_reason?: string | null;
}

export interface RequirementOption {
  requirement_id: string;
  label: string;
  issuer: string;
  status: RequirementStatus;
  case_id: string;
}

export interface DocumentMeta {
  subject?: string;
  from_name?: string;
  message_id?: string;
  date?: string;
  body_preview?: string;
  caption?: string;
  hint_client_id?: string;
}

export interface InboxItem {
  id: string;
  filename: string;
  pages: number;
  mime: string;
  status: DocumentStatus;
  version: number;
  channel: Channel | '';
  source: DocumentSource;
  entry: DocumentEntry;
  sender: string;
  sender_label: string;
  created_at: number;
  kind: KindId | null;
  kind_label: string | null;
  year: number | null;
  client: ClientRef | null;
  case_id: string | null;
  requirement_id: string | null;
  requirement_label: string | null;
  assigned_by: string;
  suggestion: Suggestion | null;
  explanation: string;
  meta: DocumentMeta;
  assigned_by_name: string | null;
  reviewed_by_name: string | null;
  readable_pages: number[] | null;
  /** Staff-only reason a document was marked not relevant; `explanation` stays neutral. */
  dismiss_reason?: string | null;
  /** Why the document is where it is; `explanation` holds the matching sentence. */
  explanation_code?: string;
  /** The document names someone other than the client it is filed or suggested for. */
  identity_warning?: IdentityWarning | null;
  /** Why it was filed (the analyzer's reasons, or who filed it). */
  filed_reasons?: string[];
  /** `no_id_found`: the document has no readable ID number at all. */
  identity_note?: string | null;
  /** For a portal upload: the client whose portal it came through. */
  arrival_client?: { id: string; name: string } | null;
}

export type InboxTab = 'todo' | 'review' | 'done';

export interface InboxCounts {
  todo: number;
  review: number;
  done: number;
  problems: number;
}

export interface InboxProblem {
  id: string;
  channel: Channel | '';
  sender_label: string;
  created_at: number;
  status?: 'failed' | 'non_document';
  reason: string;
  reason_text?: string;
  detail: string;
}

export interface InboxResponse {
  counts: InboxCounts;
  items: InboxItem[];
  problems: InboxProblem[];
}

export interface InboxQuery {
  tab: InboxTab;
  channel?: Channel | '';
  q?: string;
  limit?: number;
  offset?: number;
}

export interface IdentifierHit {
  value: string;
  page: number;
  context: 'person_id' | 'deductions_file' | 'company' | 'unknown';
  checksum_valid: boolean;
  snippet?: string;
}

export interface AnalysisSummary {
  engine?: string;
  engine_version?: string;
  kind?: KindId | null;
  kind_score?: number;
  kind_evidence?: string[];
  year?: number | null;
  year_evidence?: string;
  identifiers?: IdentifierHit[];
  issuer?: string | null;
  declared_pages?: number | null;
  readable_pages?: number[];
  ocr_used?: boolean;
  text_sources?: string[];
  warnings?: string[];
  route?: { external: boolean; reason: string };
  owner_basis?: string;
}

export interface DocumentDetail extends InboxItem {
  proposal: Proposal | Record<string, never>;
  analysis: AnalysisSummary;
  sha256: string;
  byte_count: number;
  supersedes: string | null;
  history: { actor: string; action: string; details: Record<string, unknown>; time: number }[];
  /** Short Hebrew analyzer notes for staff. */
  notes?: string[];
  /** The list line that filing this document created, while it can still be removed. */
  created_line?: { requirement_id: string; label: string } | null;
}

export interface AssignRequest {
  version: number;
  client_id: string;
  year: number;
  kind: KindId;
  owner_identifier?: string;
  issuer?: string;
  requirement_id?: string;
  create_case?: boolean;
  create_requirement?: boolean;
  /** Add a second line for another issuer instead of filling the existing one. */
  new_line?: boolean;
  /** Replace the document already on the line. */
  replace?: boolean;
  /** Staff reason for filing although the document names someone else. */
  override_reason?: string;
  /** Reason for filing under a new line in another person's name. */
  other_owner_reason?: string;
  /** Reason for moving a portal upload to another client's case. */
  move_reason?: string;
}

export interface AssignResponse {
  document: CaseDocument;
  case: CaseData;
  requirement: Requirement;
  /** The contract does not say whether these are flags or objects; both are accepted. */
  created: { case: unknown; requirement: unknown };
}

export interface EmailFileResponse {
  message: { from: string; from_name: string; subject: string; date: string };
  documents: { document: CaseDocument; duplicate: boolean }[];
  skipped: { filename: string; reason: string; detail?: string }[];
}

// ---------- v0.2: clients and contacts ----------

export interface ClientCaseSummary {
  id: string;
  year: number;
  missing: number;
  received: number;
  approved: number;
  total: number;
  closed: boolean;
}

export interface ClientListItem {
  id: string;
  name: string;
  identifier: string;
  phone: string;
  email: string;
  occupation: string;
  sector: Sector;
  /** Neutral Hebrew label for the sector, from the server. */
  sector_label?: string;
  entity_type: EntityType;
  version: number;
  cases: ClientCaseSummary[];
}

export interface ClientList {
  total: number;
  items: ClientListItem[];
}

/** `GET /api/clients/{id}`. */
export interface ClientDetail {
  client: ClientListItem;
  cases: CaseData[];
  contacts: Contact[];
}

export interface ClientPatch {
  version: number;
  name?: string;
  identifier?: string;
  entity_type?: EntityType;
  sector?: Sector;
  occupation?: string;
  phone?: string;
  email?: string;
  license?: string;
  /** '' removes the partner. */
  partner_identifier?: string;
  partner_name?: string;
}

export interface NewCaseRequest {
  year: number;
  requirements?: KindId[];
  copy_from_year?: number;
}

export interface Contact {
  id: string;
  name: string;
  phone: string | null;
  email: string | null;
  active: boolean;
  client_id?: string | null;
  can_view_documents?: boolean;
  created_at?: number;
}

export interface NewContactRequest {
  name: string;
  phone?: string;
  email?: string;
  can_view_documents: boolean;
}

export interface ContactPatch {
  active?: boolean;
  name?: string;
  phone?: string;
  email?: string;
}

// ---------- v0.2: operations ----------

export type ConnectionId = 'email' | 'whatsapp' | 'analysis' | 'liram' | 'storage' | 'scanner';
export type ConnectionState = 'connected' | 'manual_only' | 'error' | 'simulator' | 'off';

export interface Connection {
  id: ConnectionId;
  label: string;
  state: ConnectionState;
  detail: string;
  last_success_at: number | null;
  last_error: string | null;
  /** The connector's own wording, for administrators only. */
  technical?: { detail?: string | null; last_error?: string | null } | null;
  counts: Partial<Record<'today' | 'week' | 'pending' | 'failed', number>>;
}

/** `GET /api/history`: audit entries with names resolved on the server. */
export interface HistoryEntry {
  id: string;
  time: number;
  action: string;
  actor: string;
  actor_name: string | null;
  object_id: string;
  client: { id: string; name: string } | null;
  document: { id: string; filename: string; kind_label: string | null } | null;
  year: number | null;
  details: Record<string, unknown>;
}

export interface HistoryPage {
  total: number;
  items: HistoryEntry[];
}

/** Error body of v0.2 endpoints. v0.1 endpoints return a plain string `detail`. */
export interface ApiErrorBody {
  detail?: string | { code?: string; message?: string } | unknown[];
}
