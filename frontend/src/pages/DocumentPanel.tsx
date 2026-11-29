import { useEffect, useState } from 'react';
import { ApiError, clients, documents } from '../api';
import { Button, IconButton } from '../components/Button';
import { ClientPicker } from '../components/ClientPicker';
import { Dialog } from '../components/Dialog';
import { Checkbox, SelectField, TextField } from '../components/Field';
import { Icon } from '../components/Icon';
import { InlineReason } from '../components/InlineReason';
import { Notice } from '../components/Notice';
import { Status } from '../components/Status';
import { useToast } from '../components/Toast';
import { groupedCatalog, useApp } from '../lib/app';
import { actorName, CHANNEL_LABEL, channelOf, DOCUMENT_STATUS, shortName } from '../lib/copy';
import { assignLabel, dismissedSentence, senderOf, whatOf } from '../lib/describe';
import { CURRENT_TAX_YEAR, formatFull, formatWhen, yearChoices } from '../lib/format';
import { historySentence } from '../lib/history';
import { FileName } from '../components/FileName';
import { operations } from '../api';
import { messageOf, useAction, useLoad } from '../lib/hooks';
import { hrefOf } from '../lib/router';
import type { CaseData, ClientRef, DocumentDetail, ExtractedField, IdentityWarning, Proposal, Requirement, RequirementOption } from '../types';
import { NewClientForm } from './NewClient';

export type PanelFocus = 'auto' | 'client' | 'review';

const DISMISS_REASONS = ['כפילות של מסמך שכבר יש', 'לא שייך למשרד', 'פרסומת או הודעה כללית', 'ריק או לא קריא'];

interface PanelProps {
  id: string;
  focus?: PanelFocus;
  onClose: () => void;
  onChanged: () => void;
}

function proposalOf(detail: DocumentDetail): Partial<Proposal> {
  return detail.proposal as Partial<Proposal>;
}

export function DocumentPanel({ id, focus = 'auto', onClose, onChanged }: PanelProps) {
  const loaded = useLoad(() => documents.detail(id), [id]);
  const [moving, setMoving] = useState(false);
  const detail = loaded.data;

  async function changed() {
    setMoving(false);
    await loaded.reload();
    onChanged();
  }

  const title = detail ? whatOf(detail.kind ? detail : { kind: detail.suggestion?.kind ?? null, kind_label: detail.suggestion?.kind_label ?? null, year: detail.suggestion?.year ?? null }) : 'מסמך';
  const status = detail ? DOCUMENT_STATUS[detail.status] : null;
  const filed = detail && detail.requirement_id && ['review', 'needs_completion'].includes(detail.status);
  const assignable = detail && ['queued', 'needs_matching', 'restricted'].includes(detail.status);

  return (
    <Dialog title={title} onClose={onClose} size="full" headerExtra={status && <Status tone={status.tone} label={status.label} />}>
      {loaded.error && <Notice kind="error">{loaded.error}</Notice>}
      {!detail && !loaded.error && <p className="muted">פותחים את המסמך…</p>}
      {detail && (
        <div className="doc-panel">
          <OriginalViewer detail={detail} />
          <section className="doc-panel__facts" aria-label="מה זיהינו">
            <ArrivalLine detail={detail} />
            {detail.identity_warning && <IdentityWarningBox warning={detail.identity_warning} />}
            {(assignable || moving) && (
              <AssignForm detail={detail} autoFocusClient={focus === 'client' || moving} moving={moving} onDone={changed} onCancelMove={() => setMoving(false)} />
            )}
            {filed && !moving && <FiledView detail={detail} onDone={changed} onMove={() => setMoving(true)} />}
            {detail.status === 'approved' && <ApprovedView detail={detail} onDone={changed} />}
            {detail.status === 'dismissed' && <DismissedView detail={detail} onDone={changed} />}
            {detail.status === 'superseded' && <Notice kind="info">יש גרסה חדשה יותר של המסמך הזה בתיק. המקור הזה נשמר.</Notice>}
            <DocumentHistory detail={detail} />
          </section>
        </div>
      )}
    </Dialog>
  );
}

// ---------- the original ----------

const ZOOMS = [0.75, 1, 1.25, 1.5, 2];

function OriginalViewer({ detail }: { detail: DocumentDetail }) {
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [previewFailed, setPreviewFailed] = useState(false);
  const pages = Math.max(1, detail.pages);
  const isPdf = detail.mime === 'application/pdf';

  return (
    <section className="viewer" aria-label="המסמך המקורי">
      <div className="viewer__bar">
        <span className="grow viewer__name" title={detail.filename}><FileName>{detail.filename}</FileName></span>
        {pages > 1 && (
          <span className="row viewer__pages" role="group" aria-label="מעבר בין עמודים">
            <IconButton icon="back" label="העמוד הקודם" onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page === 1} />
            <span aria-live="polite">עמוד {page} מתוך {pages}</span>
            <IconButton icon="chevron" label="העמוד הבא" onClick={() => setPage(p => Math.min(pages, p + 1))} disabled={page === pages} />
          </span>
        )}
        {!previewFailed && (
          <span className="row" role="group" aria-label="גודל התצוגה">
            <IconButton icon="zoomOut" label="הקטנה" onClick={() => setZoom(z => ZOOMS[Math.max(0, ZOOMS.indexOf(z) - 1)])} disabled={zoom === ZOOMS[0]} />
            <span className="viewer__zoom">{Math.round(zoom * 100)}%</span>
            <IconButton icon="zoomIn" label="הגדלה" onClick={() => setZoom(z => ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(z) + 1)])} disabled={zoom === ZOOMS[ZOOMS.length - 1]} />
          </span>
        )}
      </div>
      <div className="viewer__canvas">
        {!previewFailed ? (
          <img
            key={page}
            src={documents.previewUrl(detail.id, page)}
            alt={`עמוד ${page} של ${detail.filename}`}
            style={{ width: `${zoom * 100}%` }}
            onError={() => setPreviewFailed(true)}
          />
        ) : isPdf ? (
          <iframe title={`המסמך המקורי: ${detail.filename}`} src={documents.contentUrl(detail.id) + `#page=${page}&view=FitH`} />
        ) : (
          <img src={documents.contentUrl(detail.id)} alt={`המסמך המקורי: ${detail.filename}`} />
        )}
      </div>
      <p className="viewer__foot muted small">
        {pages === 1 ? 'עמוד אחד' : `${pages} עמודים`} · המקור נשמר בדיוק כמו שהגיע
      </p>
    </section>
  );
}

// ---------- how it arrived ----------

function ArrivalLine({ detail }: { detail: DocumentDetail }) {
  const channel = channelOf(detail.channel, detail.source);
  const meta = detail.meta;
  return (
    <div className="arrival">
      <p>
        <b>{CHANNEL_LABEL[channel]}</b> · <bdi>{senderOf(detail)}</bdi> · <span title={formatFull(detail.created_at)}>{formatWhen(detail.created_at)}</span>
      </p>
      {(meta.subject || meta.caption) && <p className="muted">"{meta.subject || meta.caption}"</p>}
      {meta.body_preview && (
        <details className="disclosure">
          <summary><Icon name="chevron" size={16} />מה היה כתוב בהודעה</summary>
          <p className="arrival__body">{meta.body_preview}</p>
        </details>
      )}
    </div>
  );
}

function DismissedView({ detail, onDone }: { detail: DocumentDetail; onDone: () => Promise<void> }) {
  const { busy, error, run } = useAction();
  const notify = useToast();
  async function restore() {
    if (await run(() => documents.restore(detail.id, detail.version))) {
      notify('המסמך חזר לטיפול, בלשונית "מחכים לך".');
      await onDone();
    }
  }
  return (
    <div className="stack">
      <Notice kind="info">{dismissedSentence(detail)} המקור נשמר.</Notice>
      {error && <Notice kind="error">{error}</Notice>}
      <div><Button variant="secondary" icon="refresh" onClick={restore} busy={busy}>החזרה לטיפול</Button></div>
    </div>
  );
}

/** The document names someone other than the client it is filed or suggested for. Said plainly, with names. */
function IdentityWarningBox({ warning }: { warning: IdentityWarning }) {
  return (
    <div className="identity-box" role="alert">
      <Icon name="alert" size={22} />
      <div className="grow">
        <p><b>{warning.text}</b></p>
        {warning.identifiers.length > 0 && (
          <ul>
            {warning.identifiers.map(item => (
              <li key={item.value}>
                ת״ז <bdi dir="ltr">{item.value}</bdi> — {item.client ? shortName(item.client.name) : 'לא נמצאת ברשימת הלקוחות'}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function Reasons({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return <p className="reasons"><b>למה?</b> {items.join(' · ')}</p>;
}

/** "קריאה מחדש": the server reads the original again. */
function ReanalyzeButton({ detail, onDone }: { detail: DocumentDetail; onDone: () => Promise<void> }) {
  const notify = useToast();
  const [busy, setBusy] = useState(false);
  async function reanalyze() {
    setBusy(true);
    try {
      await documents.reanalyze(detail.id, detail.version);
      notify('המסמך נקרא מחדש. התוצאה תופיע כאן בעוד כמה שניות.');
      await onDone();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    } finally {
      setBusy(false);
    }
  }
  return <Button variant="quiet" icon="refresh" onClick={reanalyze} busy={busy}>קריאה מחדש</Button>;
}

/** Analyzer warnings, quietly, in Hebrew. */
function AnalysisNotes({ detail }: { detail: DocumentDetail }) {
  const notes = detail.notes ?? [];
  if (!notes.length) return null;
  return (
    <ul className="analysis-notes" aria-label="הערות מהקריאה">
      {notes.map(note => <li key={note}><Icon name="info" size={16} />{note}</li>)}
    </ul>
  );
}

// ---------- assigning ----------

interface Target {
  caseData: CaseData | null;
  /** Requirements this document can fill: same kind, owner and a compatible issuer. */
  requirements: Requirement[];
  /** Every line of this kind and owner, whatever its issuer. */
  sameKind: Requirement[];
  loading: boolean;
}

/** What exists for the chosen client and year: the case, and requirements of the chosen kind. */
function useTarget(client: ClientRef | null, year: number, kind: string, owner: string, issuer: string): Target {
  const [cases, setCases] = useState<CaseData[] | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!client) {
      setCases(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    clients
      .get(client.id)
      .then(found => !cancelled && setCases(found.cases))
      .catch(() => !cancelled && setCases([]))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [client]);
  const caseData = cases?.find(item => item.year === year) ?? null;
  const sameKind = (caseData?.requirements ?? []).filter(
    r => r.kind === kind && (!r.owner_identifier || !owner || r.owner_identifier === owner) && r.status !== 'not_required',
  );
  // Same rule as the server: a requirement that names another issuer is a different slot.
  const requirements = sameKind.filter(r => !r.issuer || !issuer.trim() || r.issuer === issuer.trim());
  return { caseData, requirements, sameKind, loading };
}

interface AssignFormProps {
  detail: DocumentDetail;
  autoFocusClient: boolean;
  moving: boolean;
  onDone: () => Promise<void>;
  onCancelMove: () => void;
}

function AssignForm({ detail, autoFocusClient, moving, onDone, onCancelMove }: AssignFormProps) {
  const { catalog } = useApp();
  const notify = useToast();
  const suggestion = detail.suggestion;
  const proposal = proposalOf(detail);
  const [client, setClient] = useState<ClientRef | null>(moving ? null : suggestion?.client ?? detail.client);
  const [kind, setKind] = useState(suggestion?.kind ?? detail.kind ?? proposal.kind ?? '');
  const [year, setYear] = useState(suggestion?.year ?? detail.year ?? proposal.year ?? CURRENT_TAX_YEAR);
  const suggestedOwner = suggestion?.owner_identifier ?? proposal.owner_identifier ?? '';
  const [owner, setOwner] = useState(suggestion?.client && suggestion.client.id === (suggestion?.client ?? detail.client)?.id ? suggestedOwner : '');
  const [issuer, setIssuer] = useState(suggestion?.document_issuer ?? proposal.issuer ?? '');
  const [lineChoice, setLineChoice] = useState('');
  const [conflictOptions, setConflictOptions] = useState<RequirementOption[] | null>(null);
  const [assigning, setAssigning] = useState(false);
  const [requirementId, setRequirementId] = useState('');
  const [mode, setMode] = useState<'form' | 'dismiss' | 'new-client' | 'override'>('form');
  const [slotChoice, setSlotChoice] = useState<'' | 'replace' | 'new' | 'copy'>('');
  const [slotConflict, setSlotConflict] = useState(false);
  const { busy, error, setError, run } = useAction();
  const effectiveOwner = owner || client?.identifier || '';
  const target = useTarget(client, year, kind, effectiveOwner, issuer);
  const ownerDiffers = Boolean(client && owner && owner !== client.identifier);

  useEffect(() => {
    setRequirementId(target.requirements.length === 1 ? target.requirements[0].id : '');
  }, [target.requirements.length, target.caseData?.id]);

  // Another employer or bank already has a line of this kind: ask "same one, or an additional one?".
  const otherIssuerLines: RequirementOption[] =
    conflictOptions ??
    (target.requirements.length === 0 && issuer.trim()
      ? target.sameKind.filter(r => r.issuer && r.issuer !== issuer.trim()).map(r => ({
          requirement_id: r.id, label: r.label, issuer: r.issuer, status: r.status, case_id: target.caseData?.id ?? '',
        }))
      : []);
  const askLine = otherIssuerLines.length > 0;
  const matchesSuggestion = Boolean(suggestion && client && suggestion.client?.id === client.id && suggestion.year === year && suggestion.kind === kind);
  // The only fitting line already holds another document: never offer a filing button that will fail.
  const takenLine = target.requirements.length === 1 && target.requirements[0].document_id && target.requirements[0].document_id !== detail.id
    ? target.requirements[0] : null;
  const slotTaken = slotConflict || (suggestion?.action === 'slot_taken' && matchesSuggestion) || Boolean(takenLine && !askLine);
  const takenDoc = takenLine ? target.caseData?.documents.find(d => d.id === takenLine.document_id) : undefined;
  const existing = (matchesSuggestion ? suggestion?.existing : null) ?? (takenDoc ? { document_id: takenDoc.id, filename: takenDoc.filename, status: takenDoc.status, created_at: takenDoc.created_at } : null);
  const action = !target.caseData ? 'open_case' : askLine ? (lineChoice === 'new' ? 'add_requirement' : 'assign') : target.requirements.length ? 'assign' : 'add_requirement';
  const needsChoice = askLine ? !lineChoice : target.requirements.length > 1 && !requirementId;
  const ready = Boolean(client && kind && year && !target.loading && !target.caseData?.closed && (slotTaken ? slotChoice : !needsChoice));

  useEffect(() => {
    setLineChoice('');
    setConflictOptions(null);
    setSlotConflict(false);
    setSlotChoice('');
  }, [client?.id, year, kind]);

  // The ID the document is "on the name of" follows the chosen client, never a suggestion for someone else.
  useEffect(() => {
    if (!client) return;
    setOwner(suggestion?.client?.id === client.id ? suggestion.owner_identifier ?? '' : '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client?.id]);

  function lineFields() {
    if (slotTaken && slotChoice === 'replace') return { requirement_id: takenLine?.id ?? suggestion?.requirement_id ?? (requirementId || undefined), replace: true };
    if (slotTaken && slotChoice === 'new') return { new_line: true, issuer: issuer.trim() || undefined };
    if (lineChoice === 'new') return { new_line: true, issuer: issuer.trim() || undefined };
    if (lineChoice) return { requirement_id: lineChoice, issuer: issuer.trim() || undefined };
    return { requirement_id: requirementId || undefined, issuer: issuer.trim() || undefined };
  }

  async function assign(overrideReason?: string) {
    if (!client) return;
    if (slotTaken && slotChoice === 'copy') {
      await dismiss('כפילות של מסמך שכבר יש');
      return;
    }
    setAssigning(true);
    setError('');
    try {
      await documents.assign(detail.id, {
        version: detail.version,
        client_id: client.id,
        year,
        kind,
        owner_identifier: effectiveOwner || undefined,
        create_case: !target.caseData,
        create_requirement: true,
        ...lineFields(),
        ...(overrideReason ? { override_reason: overrideReason } : {}),
      });
      notify(`שויך לתיק של ${shortName(client.name)} לשנת ${year}. עכשיו הוא מחכה לבדיקה.`);
      await onDone();
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'choose_requirement' && Array.isArray(problem.extra.options)) {
        setConflictOptions(problem.extra.options as RequirementOption[]);
        setLineChoice('');
        return;
      }
      if (problem instanceof ApiError && problem.code === 'identity_mismatch') {
        setMode('override');
        return;
      }
      if (problem instanceof ApiError && problem.code === 'slot_taken') {
        setSlotConflict(true);
        setSlotChoice('');
        return;
      }
      setError(messageOf(problem));
    } finally {
      setAssigning(false);
    }
  }

  async function dismiss(reason: string) {
    const done = await run(() => documents.dismiss(detail.id, detail.version, reason));
    if (!done) return;
    notify('סומן כלא רלוונטי. המקור נשמר.', {
      action: {
        label: 'ביטול',
        run: () => {
          documents.restore(done.id, done.version).then(onDone, problem => notify(messageOf(problem), { error: true }));
        },
      },
    });
    await onDone();
  }

  const offerNewClient = suggestion?.action === 'new_client' && !client && !moving && Boolean(suggestedOwner);

  if (mode === 'new-client') {
    return (
      <div className="stack">
        <h3>לקוח חדש</h3>
        <NewClientForm
          compact
          initialIdentifier={suggestedOwner}
          initialYear={year}
          initialKinds={kind ? [kind] : undefined}
          onCancel={() => setMode('form')}
          onCreated={created => {
            setClient({ id: created.client_id, name: created.name, identifier: created.client?.identifier ?? suggestedOwner });
            setMode('form');
          }}
        />
      </div>
    );
  }

  return (
    <div className="stack">
      <h3 className="facts-title">{moving ? 'העברה ללקוח אחר' : 'מה זיהינו'}</h3>
      {detail.status === 'queued' && <Notice kind="info">קוראים את המסמך… אפשר כבר לשייך בעצמכם.</Notice>}
      {detail.status !== 'restricted' && detail.channel === 'whatsapp' && ['106', '867', 'id'].includes(kind) && (
        <Notice kind="info">הגיע בוואטסאפ. לפני השיוך כדאי לוודא במקור שהמסמך באמת של הלקוח.</Notice>
      )}
      {detail.status === 'restricted' && (
        <Notice kind="warn">המסמך הגיע בוואטסאפ. מסמכים כאלה לא משויכים אוטומטית — בדקו במקור שהוא באמת של הלקוח, ורק אז שייכו.</Notice>
      )}
      {suggestion && suggestion.reasons.length > 0 && !moving && (
        <p className="reasons"><b>למה?</b> {suggestion.reasons.join(' · ')}</p>
      )}
      {!suggestion && detail.explanation && !moving && <p className="reasons">{detail.explanation}</p>}
      {!moving && <AnalysisNotes detail={detail} />}

      {!moving && (suggestion?.candidates?.length ?? 0) > 0 && (
        <div className="quick-clients" role="group" aria-label="לקוחות שמתאימים">
          <span className="muted small">בחירה מהירה:</span>
          {suggestion!.candidates!.map(candidate => (
            <button key={candidate.id} type="button" className="chip" aria-pressed={client?.id === candidate.id} onClick={() => setClient(candidate)}>
              {shortName(candidate.name)} <bdi dir="ltr" className="muted">{candidate.identifier}</bdi>
            </button>
          ))}
        </div>
      )}

      <ClientPicker label="של מי המסמך?" value={client} onChange={setClient} autoFocus={autoFocusClient} />
      <div className="field-grid">
        <SelectField label="סוג המסמך" value={kind} onChange={e => setKind(e.target.value)}>
          <option value="" disabled>בחירת סוג</option>
          {groupedCatalog(catalog).map(([group, entries]) => (
            <optgroup key={group} label={group}>
              {entries.map(entry => <option key={entry.id} value={entry.id}>{entry.label}</option>)}
            </optgroup>
          ))}
        </SelectField>
        <SelectField label="שנת מס" value={year} onChange={e => setYear(Number(e.target.value))}>
          {yearChoices().map(y => <option key={y} value={y}>{y}</option>)}
        </SelectField>
      </div>

      <details className="disclosure" open={ownerDiffers || undefined}>
        <summary><Icon name="chevron" size={16} />עוד פרטים: על שם מי המסמך ומי הוציא אותו</summary>
        <div className="field-grid">
          <TextField label="ת״ז של מי שהמסמך על שמו" hint="כשהמסמך על שם בן או בת זוג, למשל" value={owner} onChange={e => setOwner(e.target.value.replace(/\D/g, '').slice(0, 9))} inputMode="numeric" dir="ltr" placeholder={client?.identifier ?? ''} />
          <TextField label="מי הוציא את המסמך (מעסיק, בנק)" value={issuer} onChange={e => setIssuer(e.target.value)} />
        </div>
      </details>

      {slotTaken && <SlotChoice existing={existing} kind={kind} value={slotChoice} onChange={setSlotChoice} />}
      {!slotTaken && askLine && (
        <LineChoice kind={kind} issuer={issuer.trim()} options={otherIssuerLines} value={lineChoice} onChange={setLineChoice} />
      )}
      {!slotTaken && !askLine && target.requirements.length > 1 && (
        <fieldset className="stack-sm">
          <legend>לאיזה מסמך ברשימה?</legend>
          {target.requirements.map(r => (
            <label key={r.id} className="check check--boxed">
              <input type="radio" name="requirement" checked={requirementId === r.id} onChange={() => setRequirementId(r.id)} />
              <span>{r.label}{r.issuer ? ` · ${r.issuer}` : ''}{r.document_id ? ' · כבר יש מסמך' : ''}</span>
            </label>
          ))}
        </fieldset>
      )}
      {client && !target.loading && !askLine && !slotTaken && <TargetHint target={target} year={year} client={client} />}
      {error && <Notice kind="error">{error}</Notice>}

      {mode === 'override' ? (
        <InlineReason
          label="במסמך מופיעה ת״ז של מישהו אחר. למה לשייך בכל זאת?"
          confirmLabel="שיוך עם הסבר"
          placeholder="למשל: המסמך על שם בן הזוג, והוא חלק מהתיק"
          onConfirm={reason => assign(reason)}
          onCancel={() => setMode('form')}
          busy={assigning}
        />
      ) : mode === 'dismiss' ? (
        <InlineReason
          label="למה המסמך לא רלוונטי?"
          confirmLabel="סימון כלא רלוונטי"
          quickReasons={DISMISS_REASONS}
          onConfirm={dismiss}
          onCancel={() => setMode('form')}
          busy={busy}
        />
      ) : (
        <div className="facts-actions">
          {offerNewClient ? (
            <Button large icon="userPlus" onClick={() => setMode('new-client')}>לקוח חדש עם ת״ז {suggestedOwner}</Button>
          ) : (
            <Button large onClick={() => assign()} disabled={!ready} busy={assigning || busy} icon="folder">
              {slotTaken ? SLOT_LABELS[slotChoice || 'none'] : client ? assignLabel(action, year) : 'שיוך לתיק'}
            </Button>
          )}
          <div className="row">
            {moving ? (
              <Button variant="quiet" onClick={onCancelMove}>ביטול ההעברה</Button>
            ) : (
              <Button variant="quiet" onClick={() => setMode('dismiss')}>לא רלוונטי</Button>
            )}
            <Button variant="quiet" icon="userPlus" onClick={() => setMode('new-client')}>הלקוח לא ברשימה? לקוח חדש</Button>
            {!moving && detail.status !== 'queued' && <ReanalyzeButton detail={detail} onDone={onDone} />}
          </div>
        </div>
      )}
    </div>
  );
}

const SLOT_LABELS: Record<string, string> = {
  none: 'בחירה מה לעשות',
  replace: 'החלפת המסמך הקודם',
  new: 'הוספה כשורה נוספת',
  copy: 'סימון ככפילות',
};

/** The line already holds a document: replace it, add another line, or mark this one as a copy. */
function SlotChoice({ existing, kind, value, onChange }: { existing: NonNullable<DocumentDetail['suggestion']>['existing']; kind: string; value: string; onChange: (value: 'replace' | 'new' | 'copy') => void }) {
  const who = issuerWord(kind);
  return (
    <fieldset className="stack-sm">
      <legend>במקום הזה בתיק כבר יש מסמך. מה זה המסמך החדש?</legend>
      {existing && (
        <p className="muted small">
          כבר בתיק: <FileName>{existing.filename}</FileName> · {DOCUMENT_STATUS[existing.status]?.label ?? ''} · {formatWhen(existing.created_at)}
        </p>
      )}
      <label className="check check--boxed">
        <input type="radio" name="slot" checked={value === 'replace'} onChange={() => onChange('replace')} />
        <span><b>גרסה מתוקנת</b> — המסמך החדש יחליף את הקודם. הקודם נשמר בהיסטוריה.</span>
      </label>
      <label className="check check--boxed">
        <input type="radio" name="slot" checked={value === 'new'} onChange={() => onChange('new')} />
        <span><b>מסמך נוסף</b> — למשל מ{who} נוסף. תיווסף שורה חדשה ברשימה.</span>
      </label>
      <label className="check check--boxed">
        <input type="radio" name="slot" checked={value === 'copy'} onChange={() => onChange('copy')} />
        <span><b>אותו מסמך שוב</b> — יסומן ככפילות ולא רלוונטי. המקור נשמר.</span>
      </label>
    </fieldset>
  );
}

function issuerWord(kind: string): string {
  if (kind === '106') return 'מעסיק';
  if (kind === '867') return 'בנק';
  return 'גוף';
}

function LineChoice({ kind, issuer, options, value, onChange }: { kind: string; issuer: string; options: RequirementOption[]; value: string; onChange: (value: string) => void }) {
  const who = issuerWord(kind);
  return (
    <fieldset className="stack-sm">
      <legend>בתיק כבר יש שורה כזו מ{who} אחר. מה זה?</legend>
      {options.map(option => (
        <label key={option.requirement_id} className="check check--boxed">
          <input type="radio" name="line" checked={value === option.requirement_id} onChange={() => onChange(option.requirement_id)} />
          <span>זה אותו {who} — לעדכן את השורה הקיימת (<bdi>{option.issuer || option.label}</bdi>)</span>
        </label>
      ))}
      <label className="check check--boxed">
        <input type="radio" name="line" checked={value === 'new'} onChange={() => onChange('new')} />
        <span>{who} נוסף — להוסיף שורה חדשה{issuer ? <> (<bdi>{issuer}</bdi>)</> : ''}</span>
      </label>
    </fieldset>
  );
}

function TargetHint({ target, year, client }: { target: Target; year: number; client: ClientRef }) {
  const name = shortName(client.name);
  if (target.caseData?.closed) return <Notice kind="warn">התיק של {name} לשנת {year} סגור. אי אפשר להוסיף אליו מסמכים.</Notice>;
  if (!target.caseData) return <p className="muted small">ל{name} אין עדיין תיק לשנת {year}. נפתח אותו יחד עם השיוך.</p>;
  if (!target.requirements.length) return <p className="muted small">המסמך הזה עוד לא ברשימת החומרים של {name} לשנת {year}. נוסיף אותו לרשימה.</p>;
  const taken = target.requirements.find(r => r.document_id && r.document_id !== '');
  if (taken && target.requirements.length === 1) return <p className="muted small">כבר התקבל מסמך כזה בתיק.</p>;
  return null;
}

// ---------- filed: review and approval ----------

function fieldsOf(detail: DocumentDetail): ExtractedField[] {
  const proposal = proposalOf(detail);
  return (proposal.approved_fields ?? proposal.fields ?? []).map(field => ({ ...field }));
}

function FiledView({ detail, onDone, onMove }: { detail: DocumentDetail; onDone: () => Promise<void>; onMove: () => void }) {
  const { names } = useApp();
  const notify = useToast();
  const [fields, setFields] = useState<ExtractedField[]>(() => fieldsOf(detail));
  const [checked, setChecked] = useState(false);
  const [mode, setMode] = useState<'idle' | 'completion' | 'override'>('idle');
  const [identityConflict, setIdentityConflict] = useState(false);
  const { busy, error, setError, run } = useAction();
  const clientName = detail.client ? shortName(detail.client.name) : 'הלקוח';
  const by = detail.assigned_by === 'auto' || !detail.assigned_by ? 'אוטומטית' : `על ידי ${shortName(actorName(detail.assigned_by, names))}`;

  async function approve(overrideReason?: string) {
    setError('');
    try {
      await documents.review(detail.id, {
        version: detail.version,
        requirement_id: detail.requirement_id!,
        decision: 'approve',
        fields: fields.length ? fields : null,
        confirm_complete: true,
        ...(overrideReason ? { override_reason: overrideReason } : {}),
      });
      notify(`${detail.kind_label ?? 'המסמך'} של ${clientName} נבדק ואושר.`);
      await onDone();
    } catch (problem) {
      setError(messageOf(problem));
      if (problem instanceof ApiError && problem.status === 409 && !overrideReason) {
        setIdentityConflict(problem.code === 'identity_mismatch');
        setMode('override');
      }
    }
  }

  async function requestCompletion(reason: string) {
    const done = await run(() =>
      documents.review(detail.id, { version: detail.version, requirement_id: detail.requirement_id!, decision: 'request_completion', reason }),
    );
    if (done) {
      notify('נרשמה בקשת השלמה. המסמך מסומן בתיק כ"נדרשת השלמה".');
      await onDone();
    }
  }

  return (
    <div className="stack">
      <div className="filed">
        <Icon name="folder" size={22} />
        <div className="grow">
          <p><b>שויך לתיק של {clientName}</b> · {whatOf(detail)}</p>
          <p className="muted small">{detail.requirement_label ? `${detail.requirement_label} · ` : ''}שויך {by}</p>
        </div>
        {detail.client && <a className="link-btn" href={hrefOf({ name: 'client', id: detail.client.id, year: detail.year ?? undefined })}>לתיק</a>}
      </div>
      <Reasons items={detail.filed_reasons} />
      {detail.status === 'needs_completion' && detail.explanation && <Notice kind="warn">ביקשנו השלמה: {detail.explanation}</Notice>}
      <AnalysisNotes detail={detail} />

      <FieldValues fields={fields} pages={detail.pages} onChange={setFields} />

       <Checkbox boxed label="בדקתי על שם מי המסמך, את השנה ואת כל העמודים" checked={checked} onChange={e => setChecked(e.target.checked)} />
      {error && <Notice kind="error">{error}</Notice>}

      {mode === 'override' && (
        <InlineReason
          label={identityConflict ? 'במסמך מופיעה ת״ז של מישהו אחר. למה בכל זאת?' : 'המסמך לא תואם בדיוק את מה שנרשם בתיק. למה לאשר בכל זאת?'}
          confirmLabel="אישור עם הסבר"
          onConfirm={reason => run(() => approve(reason))}
          onCancel={() => setMode('idle')}
          busy={busy}
        />
      )}
      {mode === 'completion' && (
        <InlineReason
          label="מה חסר? (הלקוח יראה את זה)"
          confirmLabel="שליחת בקשת השלמה"
          quickReasons={['חסר עמוד', 'התמונה לא ברורה', 'זו לא השנה הנכונה']}
          onConfirm={requestCompletion}
          onCancel={() => setMode('idle')}
          busy={busy}
        />
      )}
      {mode === 'idle' && (
        <div className="facts-actions">
          <Button large icon="check" onClick={() => run(() => approve())} disabled={!checked} busy={busy}>אישור סופי</Button>
          <div className="row">
            <Button variant="quiet" onClick={() => setMode('completion')}>בקשת השלמה מהלקוח</Button>
            <Button variant="quiet" onClick={onMove}>העברה ללקוח אחר</Button>
            <ReanalyzeButton detail={detail} onDone={onDone} />
          </div>
        </div>
      )}
    </div>
  );
}

function FieldValues({ fields, pages, onChange, readOnly }: { fields: ExtractedField[]; pages: number; onChange?: (next: ExtractedField[]) => void; readOnly?: boolean }) {
  if (!fields.length) {
    return <p className="muted">לא נקראו ערכים מהמסמך הזה. כדאי לבדוק מול המקור.</p>;
  }
  return (
    <fieldset className="values">
      <legend>ערכים שנקראו מהמסמך</legend>
      {fields.map((field, index) => (
        <div key={index} className="value-row">
          <TextField
            label={field.label}
            value={field.value ?? ''}
            readOnly={readOnly}
            dir="ltr"
            hint={`עמוד ${Math.min(field.page, pages)}${field.source_code ? ` · קוד ${field.source_code} בטופס` : ''}`}
            onChange={e => onChange?.(fields.map((item, j) => (j === index ? { ...item, value: e.target.value || null } : item)))}
          />
        </div>
      ))}
    </fieldset>
  );
}

function ApprovedView({ detail, onDone }: { detail: DocumentDetail; onDone: () => Promise<void> }) {
  const { names } = useApp();
  const notify = useToast();
  const [reopening, setReopening] = useState(false);
  const { busy, error, run } = useAction();
  const proposal = proposalOf(detail);
  const fields = fieldsOf(detail);
  const reviewer = detail.reviewed_by_name ?? (proposal.reviewed_by ? actorName(proposal.reviewed_by, names) : '');

  async function reopen(reason: string) {
    if (await run(() => documents.reopen(detail.id, detail.version, reason))) {
      notify('האישור בוטל. המסמך חזר לבדיקה, והשורה בתיק מסומנת שוב כ"התקבל".');
      setReopening(false);
      await onDone();
    }
  }

  return (
    <div className="stack">
      <div className="filed filed--approved">
        <Icon name="checkCircle" size={22} />
        <div className="grow">
          <p><b>נבדק ואושר</b> · {detail.client ? shortName(detail.client.name) : ''} · {whatOf(detail)}</p>
          {reviewer && <p className="muted small">על ידי {shortName(reviewer)}{proposal.reviewed_at ? `, ${formatWhen(proposal.reviewed_at)}` : ''}</p>}
        </div>
        {detail.client && <a className="link-btn" href={hrefOf({ name: 'client', id: detail.client.id, year: detail.year ?? undefined })}>לתיק</a>}
      </div>
      <Reasons items={detail.filed_reasons} />
      {fields.length > 0 && <FieldValues fields={fields} pages={detail.pages} readOnly />}
      {error && <Notice kind="error">{error}</Notice>}
      {reopening ? (
        <InlineReason
          label="למה לבטל את האישור?"
          confirmLabel="ביטול האישור"
          quickReasons={['אושר ללקוח הלא נכון', 'חסר עמוד', 'התקבלה גרסה מתוקנת']}
          onConfirm={reopen}
          onCancel={() => setReopening(false)}
          busy={busy}
        />
      ) : (
        <div><Button variant="quiet" onClick={() => setReopening(true)}>ביטול אישור</Button></div>
      )}
    </div>
  );
}

function DocumentHistory({ detail }: { detail: DocumentDetail }) {
  const history = useLoad(() => operations.history({ document_id: detail.id, limit: 50 }), [detail.id, detail.version]);
  const items = history.data?.items ?? [];
  if (!items.length) return null;
  return (
    <details className="disclosure">
      <summary><Icon name="chevron" size={16} />מה קרה עם המסמך</summary>
      <ol className="mini-history">
        {items.map(entry => (
          <li key={entry.id}>
            <span>{historySentence({ ...entry, client: null })}</span>
            <span className="muted small nowrap">{formatWhen(entry.time)}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
