// The v0.3 endpoints (docs/plan/V0_3_WET_TEST_SPEC.md §5–§6): analytics, staff notes and the
// importer's rejected rows. Everything the screens know about these response shapes is in this
// file: if a field is renamed when the backend is merged, change it here and nowhere else.
// Each `normalise…` function turns the wire shape into the shape the screens use, and accepts
// the small variations the spec leaves open (a list or a map of counts, a bare array or a page).
import { raw } from './api';
import type * as T from './types';

// ---------- what the screens use ----------

/** One ranked line: a code the server returned and how many times. */
export interface CodeCount {
  code: string;
  count: number;
}

export interface ErrorCount {
  stage: string;
  type: string;
  count: number;
}

export interface KindCorrections {
  kind: string;
  total: number;
  wrong: number;
}

/** When `fallback` (ask Claude only when the server's reading is not enough) could be used for a kind. */
export interface FallbackKind {
  kind: string;
  /** Calls made while the server's own reading was already sufficient. */
  sufficientCalls: number;
  /** ...of which Claude only confirmed the server's reading. */
  confirmed: number;
  /** ...of which Claude found a difference (the filing was held). */
  caughtDifference: number;
  /** Documents staff corrected after Claude had confirmed them. */
  staffWrongAfterConfirm: number;
  /** Tokens of the confirming calls: what `fallback` would save. */
  confirmedTokens: number;
  candidate: boolean;
}

export interface Summary {
  documents: number;
  /** Documents with no processing record: from before v0.3, or still in the queue. */
  notMeasured: number;
  autoFiled: number;
  held: number;
  failed: number;
  byDecision: CodeCount[];
  byError: ErrorCount[];
  reader: {
    calls: number;
    byOutcome: CodeCount[];
    tokensIn: number;
    tokensOut: number;
    /** Documents the server read well enough alone, so the external reader was not asked. */
    avoided: number;
    /** Per kind: calls made while the server's own reading was already sufficient. */
    fallbackByKind: FallbackKind[];
    fallbackMinCalls: number;
  };
  judge: { pass: number; hold: number; byCheck: CodeCount[] };
  corrections: { total: number; byCategory: CodeCount[]; byKind: KindCorrections[] };
  timings: { p50Ms: number | null; p95Ms: number | null };
}

export type DrillFilter = 'failed' | 'held' | 'corrected' | 'reader_used';

export interface DrillRow {
  documentId: string;
  /** Unix seconds. */
  receivedAt: number | null;
  channel: string;
  decisionCode: string | null;
  judgeVerdict: string | null;
  readerOutcome: string | null;
  category: string | null;
}

export interface DrillPage {
  rows: DrillRow[];
  nextCursor: string | null;
}

export type NoteStatus = 'open' | 'closed';

export interface StaffNote {
  id: string;
  documentId: string | null;
  text: string;
  actorId: string;
  /** Unix seconds. */
  at: number | null;
  status: NoteStatus;
}

export interface RejectedRow {
  /** The row number as the staff member sees it in the spreadsheet (1 is the first row). */
  row: number;
  reasonCode: string;
}

export interface ImportWarning {
  /** The row number as the staff member sees it in the spreadsheet. */
  row: number;
  code: string;
}

export interface ImportPreview extends T.ImportBatch {
  rejected: RejectedRow[];
  /** Rows that will be imported but are worth a look. */
  warnings: ImportWarning[];
  /** Sheet names of a workbook; empty for CSV or when the server does not say. */
  sheets: string[];
  /** The sheet the server read. */
  sheet: string | null;
}

/** A period for the summary; both ends Unix seconds, either may be absent. */
export interface Period {
  from?: number;
  to?: number;
}

// ---------- the wire shapes (spec §6) ----------

type WireCounts = { code?: string; outcome?: string; category?: string; key?: string; count?: number }[] | Record<string, number>;

interface WireSummary {
  documents?: number;
  not_measured?: number;
  auto_filed?: number;
  held?: number;
  failed?: number;
  by_decision?: WireCounts;
  by_error?: { stage?: string; type?: string; count?: number }[];
  reader?: {
    calls?: number; by_outcome?: WireCounts; tokens_in?: number; tokens_out?: number; avoided?: number;
    fallback_by_kind?: {
      kind?: string; sufficient_calls?: number; confirmed?: number; caught_difference?: number;
      staff_wrong_after_confirm?: number; confirmed_tokens?: number; fallback_candidate?: boolean;
    }[];
    fallback_min_calls?: number;
  };
  judge?: { pass?: number; hold?: number; by_check?: { code?: string; failed?: number }[] };
  corrections?: { total?: number; by_category?: WireCounts; by_kind?: { kind?: string; total?: number; wrong?: number }[] };
  timings?: { p50_ms?: number | null; p95_ms?: number | null };
}

interface WireDrillRow {
  document_id: string;
  received_at?: number | string | null;
  channel?: string | null;
  decision_code?: string | null;
  judge_verdict?: string | null;
  reader_outcome?: string | null;
  category?: string | null;
}

type WireDrillPage = WireDrillRow[] | { items?: WireDrillRow[]; rows?: WireDrillRow[]; next_cursor?: string | null; cursor?: string | null };

interface WireNote {
  id: string | number;
  document_id?: string | null;
  text?: string | null;
  actor_id?: string | null;
  at?: number | string | null;
  status?: string | null;
}

type WireNotes = WireNote[] | { items?: WireNote[]; notes?: WireNote[] };

interface WireImportPreview extends T.ImportBatch {
  rejected?: { row?: number; reason_code?: string }[];
  warnings?: { row?: number; code?: string }[];
  sheets?: string[];
  sheet?: string | null;
}

// ---------- normalising ----------

const num = (value: unknown): number => (typeof value === 'number' && Number.isFinite(value) ? value : 0);

/** Counts arrive as `[{code, count}]` or as `{code: count}`; either way, largest first. */
export function normaliseCounts(value: WireCounts | undefined): CodeCount[] {
  if (!value) return [];
  const list = Array.isArray(value)
    ? value.map(item => ({ code: String(item.code ?? item.outcome ?? item.category ?? item.key ?? ''), count: num(item.count) }))
    : Object.entries(value).map(([code, count]) => ({ code, count: num(count) }));
  return list.filter(item => item.count > 0).sort((a, b) => b.count - a.count);
}

/** Unix seconds from seconds, milliseconds or an ISO date string. */
export function toSeconds(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value > 1e12 ? value / 1000 : value;
  if (typeof value === 'string' && value) {
    const parsed = Date.parse(value);
    return Number.isNaN(parsed) ? null : parsed / 1000;
  }
  return null;
}

export function normaliseSummary(wire: WireSummary): Summary {
  return {
    documents: num(wire.documents),
    notMeasured: num(wire.not_measured),
    autoFiled: num(wire.auto_filed),
    held: num(wire.held),
    failed: num(wire.failed),
    byDecision: normaliseCounts(wire.by_decision),
    byError: (wire.by_error ?? [])
      .map(item => ({ stage: String(item.stage ?? ''), type: String(item.type ?? ''), count: num(item.count) }))
      .filter(item => item.count > 0)
      .sort((a, b) => b.count - a.count),
    reader: {
      calls: num(wire.reader?.calls),
      byOutcome: normaliseCounts(wire.reader?.by_outcome),
      tokensIn: num(wire.reader?.tokens_in),
      tokensOut: num(wire.reader?.tokens_out),
      avoided: num(wire.reader?.avoided),
      fallbackByKind: (wire.reader?.fallback_by_kind ?? [])
        .map(item => ({
          kind: String(item.kind ?? ''),
          sufficientCalls: num(item.sufficient_calls),
          confirmed: num(item.confirmed),
          caughtDifference: num(item.caught_difference),
          staffWrongAfterConfirm: num(item.staff_wrong_after_confirm),
          confirmedTokens: num(item.confirmed_tokens),
          candidate: item.fallback_candidate === true,
        }))
        .filter(item => item.sufficientCalls > 0),
      fallbackMinCalls: num(wire.reader?.fallback_min_calls),
    },
    judge: {
      pass: num(wire.judge?.pass),
      hold: num(wire.judge?.hold),
      byCheck: (wire.judge?.by_check ?? [])
        .map(item => ({ code: String(item.code ?? ''), count: num(item.failed) }))
        .filter(item => item.count > 0)
        .sort((a, b) => b.count - a.count),
    },
    corrections: {
      total: num(wire.corrections?.total),
      byCategory: normaliseCounts(wire.corrections?.by_category),
      byKind: (wire.corrections?.by_kind ?? [])
        .map(item => ({ kind: String(item.kind ?? ''), total: num(item.total), wrong: num(item.wrong) }))
        .filter(item => item.total > 0)
        .sort((a, b) => b.wrong - a.wrong || b.total - a.total),
    },
    timings: {
      p50Ms: typeof wire.timings?.p50_ms === 'number' ? wire.timings.p50_ms : null,
      p95Ms: typeof wire.timings?.p95_ms === 'number' ? wire.timings.p95_ms : null,
    },
  };
}

export function normaliseDrillPage(wire: WireDrillPage): DrillPage {
  const items = Array.isArray(wire) ? wire : wire.items ?? wire.rows ?? [];
  const nextCursor = Array.isArray(wire) ? null : wire.next_cursor ?? wire.cursor ?? null;
  return {
    rows: items.map(item => ({
      documentId: item.document_id,
      receivedAt: toSeconds(item.received_at),
      channel: item.channel ?? '',
      decisionCode: item.decision_code ?? null,
      judgeVerdict: item.judge_verdict ?? null,
      readerOutcome: item.reader_outcome ?? null,
      category: item.category ?? null,
    })),
    nextCursor: nextCursor ? String(nextCursor) : null,
  };
}

export function normaliseNote(wire: WireNote): StaffNote {
  return {
    id: String(wire.id),
    documentId: wire.document_id ?? null,
    text: wire.text ?? '',
    actorId: wire.actor_id ?? '',
    at: toSeconds(wire.at),
    status: wire.status === 'closed' ? 'closed' : 'open',
  };
}

function normaliseNotes(wire: WireNotes): StaffNote[] {
  const items = Array.isArray(wire) ? wire : wire.items ?? wire.notes ?? [];
  return items.map(normaliseNote).sort((a, b) => (b.at ?? 0) - (a.at ?? 0));
}

function normaliseImport(wire: WireImportPreview): ImportPreview {
  return {
    ...wire,
    rejected: (wire.rejected ?? [])
      .map(item => ({ row: num(item.row), reasonCode: String(item.reason_code ?? '') }))
      .sort((a, b) => a.row - b.row),
    warnings: (wire.warnings ?? [])
      .map(item => ({ row: num(item.row), code: String(item.code ?? '') }))
      .sort((a, b) => a.row - b.row),
    sheets: Array.isArray(wire.sheets) ? wire.sheets.map(String) : [],
    sheet: wire.sheet ?? null,
  };
}

// ---------- calls ----------

/** Text saved when a staff member reports a problem without writing anything (the field is optional). */
export const EMPTY_NOTE_TEXT = 'דווח על בעיה בלי פירוט.';

export const analytics = {
  summary: async (period: Period = {}) =>
    normaliseSummary(await raw.get<WireSummary>('/analytics/summary' + raw.query({ from: period.from, to: period.to }))),
  documents: async (filter: DrillFilter, cursor?: string | null, limit = 10) =>
    normaliseDrillPage(await raw.get<WireDrillPage>('/analytics/documents' + raw.query({ filter, limit, cursor }))),
  exportPath: '/analytics/export.csv',
  /** The CSV as a Blob, or null when the server did not give it. */
  exportCsv: () => raw.blob('/analytics/export.csv'),
};

export const notes = {
  list: async () => normaliseNotes(await raw.get<WireNotes>('/notes')),
  create: async (text: string, documentId?: string | null) =>
    normaliseNote(await raw.post<WireNote>('/notes', { text: text.trim() || EMPTY_NOTE_TEXT, document_id: documentId ?? null })),
  setStatus: async (id: string, status: NoteStatus) =>
    normaliseNote(await raw.patch<WireNote>('/notes/' + encodeURIComponent(id), { status })),
};

export const importer = {
  preview: async (file: File, year: number, sheet?: string | null, idColumn?: string | null) => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('year', String(year));
    if (sheet) form.append('sheet', sheet);
    if (idColumn) form.append('id_column', idColumn);
    return normaliseImport(await raw.call<WireImportPreview>({ method: 'POST', path: '/imports/preview', form }));
  },
};
