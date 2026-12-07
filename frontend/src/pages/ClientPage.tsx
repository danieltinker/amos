import { useEffect, useState, type FormEvent } from 'react';
import { cases as casesApi, clients } from '../api';
import { FileName } from '../components/FileName';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { Checkbox, SelectField, TextField } from '../components/Field';
import { Icon } from '../components/Icon';
import { InlineReason } from '../components/InlineReason';
import { Notice } from '../components/Notice';
import { Status } from '../components/Status';
import { Tabs, tabPanelProps } from '../components/Tabs';
import { useToast } from '../components/Toast';
import { groupedCatalog, useApp } from '../lib/app';
import { DOCUMENT_STATUS, ENTITY_TYPES, entityLabel, REQUIREMENT_STATUS, SECTORS, sectorLabel, shortName } from '../lib/copy';
import { formatPhone, formatShekels, formatWhen, yearChoices } from '../lib/format';
import { messageOf, useAction, useLoad } from '../lib/hooks';
import { hrefOf, navigate } from '../lib/router';
import type { CaseData, ClientRecord, Contact, EntityType, Requirement, Sector } from '../types';
import { AddDocuments } from './AddDocuments';
import { DocumentPanel } from './DocumentPanel';

const PROFIT_THRESHOLD_AGOROT = 7_000_000;

export function ClientPage({ id, year }: { id: string; year?: number }) {
  const loaded = useLoad(() => clients.get(id), [id]);
  const [adding, setAdding] = useState<{ requirementId?: string } | null>(null);
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const caseList = [...(loaded.data?.cases ?? [])].sort((a, b) => b.year - a.year);
  const current = caseList.find(item => item.year === year) ?? caseList[0];
  const summary = loaded.data?.client;
  const client: ClientRecord | undefined = summary && { ...summary, license: current?.client?.license ?? '' };

  useEffect(() => {
    if (current && current.year !== year) navigate({ name: 'client', id, year: current.year }, true);
  }, [current, year, id]);

  if (loaded.error) {
    return (
      <div className="page">
        <a className="link-btn back-link" href={hrefOf({ name: 'clients' })}>חזרה ללקוחות</a>
        <Notice kind="error">{loaded.errorStatus === 404 ? 'הלקוח לא נמצא. אפשר לחזור לרשימה ולחפש שוב.' : loaded.error}</Notice>
      </div>
    );
  }
  if (!loaded.data || !client) return <div className="page"><p className="muted loading-line">פותחים את התיק…</p></div>;

  const name = shortName(client.name);
  const reload = loaded.reload;
  return (
    <div className="page">
      <a className="link-btn back-link" href={hrefOf({ name: 'clients' })}>חזרה ללקוחות</a>
      <header className="page-header">
        <div>
          <h1>{name}</h1>
          <p className="muted">
            <span className="ltr">{client.identifier}</span>
            {client.occupation ? ` · ${client.occupation}` : ''} · {entityLabel(client.entity_type)}
          </p>
        </div>
        <div className="page-header__actions">
          {current && <Button icon="upload" large onClick={() => setAdding({})} disabled={current.closed}>הוספת מסמכים</Button>}
        </div>
      </header>

      <YearBar clientId={id} cases={caseList} current={current} onOpened={async opened => { await reload(); navigate({ name: 'client', id, year: opened }); }} />

      <div className="client-layout" {...(current ? tabPanelProps('case-year', current.year) : {})}>
        <div className="stack">
          {current ? (
            <>
              <RequirementLists caseData={current} onOpenDocument={setOpenDoc} onUpload={requirementId => setAdding({ requirementId })} onChanged={reload} />
              <OtherDocuments caseData={current} onOpen={setOpenDoc} />
            </>
          ) : (
            <EmptyState icon="folder" title="עוד אין תיק ללקוח הזה">פותחים תיק עם "שנה חדשה" למעלה.</EmptyState>
          )}
        </div>
        <aside className="stack client-aside">
          {current && <ProfitCard caseData={current} onChanged={reload} />}
          <DetailsCard client={client} onSaved={reload} />
          <ContactsCard clientId={id} contacts={loaded.data.contacts} onChanged={reload} />
        </aside>
      </div>

      {adding && current && (
        <AddDocuments
          presetClient={{ id: client.id, name: client.name, identifier: client.identifier }}
          presetYear={current.year}
          presetRequirementId={adding.requirementId}
          onClose={() => { setAdding(null); void reload(); }}
        />
      )}
      {openDoc && <DocumentPanel id={openDoc} onClose={() => setOpenDoc(null)} onChanged={() => void reload()} />}
    </div>
  );
}

// ---------- years ----------

function YearBar({ clientId, cases, current, onOpened }: { clientId: string; cases: CaseData[]; current?: CaseData; onOpened: (year: number) => Promise<void> }) {
  const [opening, setOpening] = useState(false);
  const free = yearChoices().filter(y => !cases.some(c => c.year === y));
  const [year, setYear] = useState(free[0] ?? 0);
  const [copy, setCopy] = useState(Boolean(current));
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await run(() => clients.openCase(clientId, { year, ...(copy && current ? { copy_from_year: current.year } : {}) }));
    if (done) {
      notify(`נפתח תיק לשנת ${year}.`);
      setOpening(false);
      await onOpened(year);
    }
  }

  return (
    <div className="year-bar">
      {current && <Tabs
        idPrefix="case-year"
        label="שנת מס"
        variant="segmented"
        value={current.year}
        onChange={y => navigate({ name: 'client', id: clientId, year: y })}
        items={[...cases].sort((a, b) => a.year - b.year).map(c => ({ id: c.year, label: String(c.year) }))}
      />}
      {!opening && free.length > 0 && <Button variant="quiet" icon="plus" onClick={() => setOpening(true)}>שנה חדשה</Button>}
      {opening && (
        <form className="year-bar__form" onSubmit={submit}>
          <SelectField label="פתיחת תיק לשנה" value={year} onChange={e => setYear(Number(e.target.value))}>
            {free.map(y => <option key={y} value={y}>{y}</option>)}
          </SelectField>
          {current && <Checkbox label={`להעתיק את רשימת המסמכים מ־${current.year}`} checked={copy} onChange={e => setCopy(e.target.checked)} />}
          <div className="row">
            <Button type="submit" variant="secondary" busy={busy}>פתיחת התיק</Button>
            <Button variant="quiet" onClick={() => setOpening(false)}>ביטול</Button>
          </div>
          {error && <Notice kind="error">{error}</Notice>}
        </form>
      )}
    </div>
  );
}

// ---------- requirements ----------

const OPEN_STATUSES = ['missing', 'needs_completion'];

interface RequirementActions {
  onOpenDocument: (id: string) => void;
  onUpload: (requirementId?: string) => void;
  onChanged: () => Promise<void>;
}

function RequirementLists({ caseData, onOpenDocument, onUpload, onChanged }: RequirementActions & { caseData: CaseData }) {
  const waiting = caseData.requirements.filter(r => OPEN_STATUSES.includes(r.status));
  const arrived = caseData.requirements.filter(r => !OPEN_STATUSES.includes(r.status));
  return (
    <>
      <section className="card" aria-labelledby="req-missing">
        <header className="card__header">
          <h2 id="req-missing">עוד לא התקבל</h2>
          <span className="muted">{waiting.length ? `${waiting.length} מתוך ${caseData.total}` : ''}</span>
        </header>
        {waiting.length ? (
          <ul className="req-list">
            {waiting.map(r => <RequirementRow key={r.id} requirement={r} caseData={caseData} onOpenDocument={onOpenDocument} onUpload={onUpload} onChanged={onChanged} />)}
          </ul>
        ) : (
          <p className="card__body muted">{caseData.total ? 'כל המסמכים ברשימה התקבלו.' : 'עוד אין רשימת מסמכים לשנה הזו.'}</p>
        )}
        <AddRequirement caseData={caseData} onAdded={onChanged} />
      </section>

      <section className="card" aria-labelledby="req-arrived">
        <header className="card__header">
          <h2 id="req-arrived">התקבל</h2>
          <span className="muted">{caseData.approved} נבדקו ואושרו</span>
        </header>
        {arrived.length ? (
          <ul className="req-list">
            {arrived.map(r => <RequirementRow key={r.id} requirement={r} caseData={caseData} onOpenDocument={onOpenDocument} onUpload={onUpload} onChanged={onChanged} />)}
          </ul>
        ) : (
          <p className="card__body muted">עוד לא התקבלו מסמכים מהרשימה.</p>
        )}
      </section>
    </>
  );
}

function RequirementRow({ requirement, caseData, onOpenDocument, onUpload, onChanged }: RequirementActions & { requirement: Requirement; caseData: CaseData }) {
  const [waiving, setWaiving] = useState(false);
  const { busy, error, run } = useAction();
  const notify = useToast();
  const status = REQUIREMENT_STATUS[requirement.status];
  const owner = requirement.owner_identifier && requirement.owner_identifier !== caseData.client?.identifier ? requirement.owner_identifier : '';

  async function waive(reason: string) {
    const done = await run(() => casesApi.notRequired(requirement.id, requirement.version, reason));
    if (done) {
      notify(`${requirement.label} סומן כלא נדרש.`);
      setWaiving(false);
      await onChanged();
    }
  }

  return (
    <li className="req-row">
      <div className="req-row__main">
        <span className="grow">
          <b>{requirement.label}</b>
          <span className="muted small">
            {[requirement.issuer, owner ? (owner === caseData.client?.partner_identifier ? `של בן/בת הזוג${caseData.client?.partner_name ? ` (${caseData.client.partner_name})` : ''}` : `של ת״ז ${owner}`) : '', requirement.reason].filter(Boolean).join(' · ')}
          </span>
        </span>
        <Status tone={status.tone} label={status.label} />
        <span className="req-row__actions">
          {requirement.document_id && (
            <Button variant="secondary" onClick={() => onOpenDocument(requirement.document_id!)}>
              {requirement.status === 'received' ? 'פתיחה ובדיקה' : 'פתיחה'}
            </Button>
          )}
          {OPEN_STATUSES.includes(requirement.status) && !caseData.closed && !requirement.document_id && (
            <Button variant="secondary" icon="upload" onClick={() => onUpload(requirement.id)}>העלאה</Button>
          )}
          {requirement.status === 'missing' && caseData.client && <CopyRequest requirement={requirement} caseData={caseData} />}
          {requirement.status === 'missing' && !waiving && !requirement.pending_client_request && (
            <Button variant="quiet" onClick={() => setWaiving(true)}>לא נדרש</Button>
          )}
        </span>
      </div>
      {requirement.pending_client_request && !waiving && (
        <ClientRequest requirement={requirement} onWaive={() => setWaiving(true)} onChanged={onChanged} />
      )}
      {waiving && (
        <InlineReason
          label={`למה ${requirement.label} לא נדרש השנה?`}
          confirmLabel="סימון כלא נדרש"
          quickReasons={['אין עבודה השנה אצל המעסיק הזה', 'הלקוח אמר שאין', 'כלול במסמך אחר']}
          onConfirm={waive}
          onCancel={() => setWaiving(false)}
          busy={busy}
        />
      )}
      {error && <Notice kind="error">{error}</Notice>}
    </li>
  );
}

/** A ready, friendly request the office can paste into WhatsApp or an email. It only copies; nothing is sent. */
export function requestText(requirement: Requirement, caseData: CaseData): string {
  const first = shortName(caseData.name).split(' ')[0];
  const from = requirement.issuer && !/^[A-Z0-9-]+$/.test(requirement.issuer) ? ` (מ${requirement.issuer})` : '';
  return [
    `שלום ${first},`,
    `כדי להשלים את הטיפול בשנת המס ${caseData.year} חסר לנו עוד מסמך אחד: ${requirement.label}${from}.`,
    'אפשר לשלוח אותו בוואטסאפ, במייל או דרך אזור המסמכים באתר המשרד. צילום ברור בטלפון מספיק.',
    'תודה רבה!',
  ].join('\n');
}

async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement('textarea');
    area.value = text;
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  }
}

function CopyRequest({ requirement, caseData }: { requirement: Requirement; caseData: CaseData }) {
  const notify = useToast();
  async function copy() {
    const ok = await copyToClipboard(requestText(requirement, caseData));
    notify(ok ? 'ההודעה הועתקה. אפשר להדביק אותה בוואטסאפ או במייל ללקוח.' : 'לא הצלחנו להעתיק. אפשר לנסות שוב.', { error: !ok });
  }
  return <Button variant="quiet" icon="mail" onClick={copy}>העתקת הודעה ללקוח</Button>;
}

/** The client wrote that they do not have this document. Staff either waive it or say it is still needed. */
function ClientRequest({ requirement, onWaive, onChanged }: { requirement: Requirement; onWaive: () => void; onChanged: () => Promise<void> }) {
  const [answering, setAnswering] = useState(false);
  const [note, setNote] = useState('');
  const { busy, error, run } = useAction();
  const notify = useToast();
  const request = requirement.pending_client_request!;

  async function stillNeeded(event: FormEvent) {
    event.preventDefault();
    if (await run(() => casesApi.resolveClientRequest(requirement.id, requirement.version, note.trim() || undefined))) {
      notify('נרשם שהמסמך עדיין נדרש.');
      await onChanged();
    }
  }

  return (
    <div className="client-request">
      <p><Icon name="question" size={18} /> <b>הלקוח כתב:</b> {request.text} <span className="muted small">({formatWhen(request.at)})</span></p>
      {answering ? (
        <form className="stack-sm" onSubmit={stillNeeded}>
          <TextField label="מה לכתוב ללקוח (לא חובה)" hint="הלקוח יראה את זה ליד המסמך בפורטל" value={note} onChange={e => setNote(e.target.value)} autoFocus />
          <div className="row">
            <Button type="submit" variant="secondary" busy={busy}>המסמך עדיין נדרש</Button>
            <Button variant="quiet" onClick={() => setAnswering(false)}>ביטול</Button>
          </div>
        </form>
      ) : (
        <div className="row">
          <Button variant="secondary" onClick={onWaive}>סימון כלא נדרש</Button>
          <Button variant="quiet" onClick={() => setAnswering(true)}>המסמך עדיין נדרש</Button>
        </div>
      )}
      {error && <Notice kind="error">{error}</Notice>}
    </div>
  );
}

function AddRequirement({ caseData, onAdded }: { caseData: CaseData; onAdded: () => Promise<void> }) {
  const { catalog } = useApp();
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState('');
  const [owner, setOwner] = useState('');
  const [issuer, setIssuer] = useState('');
  const { busy, error, run } = useAction();
  const identifier = caseData.client?.identifier ?? '';
  const partner = caseData.client?.partner_identifier ?? '';

  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await run(() => casesApi.addRequirement(caseData.id, { kind, owner_identifier: owner || identifier, issuer: issuer.trim() }));
    if (done) {
      setOpen(false);
      setKind('');
      setIssuer('');
      setOwner('');
      await onAdded();
    }
  }

  if (caseData.closed) return null;
  if (!open) {
    return (
      <div className="card__footer">
        <Button variant="quiet" icon="plus" onClick={() => setOpen(true)}>הוספת מסמך לרשימה</Button>
      </div>
    );
  }
  return (
    <form className="card__footer stack" onSubmit={submit}>
      <div className="field-grid">
        <SelectField label="איזה מסמך צריך" value={kind} onChange={e => setKind(e.target.value)} required autoFocus>
          <option value="" disabled>בחירה</option>
          {groupedCatalog(catalog).map(([group, entries]) => (
            <optgroup key={group} label={group}>
              {entries.map(entry => <option key={entry.id} value={entry.id}>{entry.label}</option>)}
            </optgroup>
          ))}
        </SelectField>
        <TextField label="מי הוציא את המסמך (לא חובה)" hint="כשיש כמה מעסיקים או בנקים" value={issuer} onChange={e => setIssuer(e.target.value)} />
      </div>
      {partner && (
        <SelectField label="על שם מי המסמך" value={owner === partner ? 'partner' : 'client'} onChange={e => setOwner(e.target.value === 'partner' ? partner : '')}>
          <option value="client">{caseData.client?.name ?? 'הלקוח'}</option>
          <option value="partner">{`בן/בת הזוג${caseData.client?.partner_name ? ` (${caseData.client.partner_name})` : ''}`}</option>
        </SelectField>
      )}
      <details className="disclosure">
        <summary><Icon name="chevron" size={16} />המסמך על שם מישהו אחר במשפחה?</summary>
        <TextField label="ת״ז של מי שהמסמך על שמו" value={owner} placeholder={identifier} onChange={e => setOwner(e.target.value.replace(/\D/g, '').slice(0, 9))} inputMode="numeric" dir="ltr" />
      </details>
      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button type="submit" variant="secondary" disabled={!kind} busy={busy}>הוספה לרשימה</Button>
        <Button variant="quiet" onClick={() => setOpen(false)}>ביטול</Button>
      </div>
    </form>
  );
}

function OtherDocuments({ caseData, onOpen }: { caseData: CaseData; onOpen: (id: string) => void }) {
  const linked = new Set(caseData.requirements.map(r => r.document_id).filter(Boolean));
  const others = caseData.documents.filter(doc => !linked.has(doc.id));
  if (!others.length) return null;
  return (
    <section className="card" aria-labelledby="other-docs">
      <header className="card__header">
        <h2 id="other-docs">מסמכים נוספים בתיק</h2>
        <span className="muted">{others.length}</span>
      </header>
      <ul className="req-list">
        {others.map(doc => {
          const status = DOCUMENT_STATUS[doc.status];
          return (
            <li key={doc.id} className="req-row">
              <div className="req-row__main">
                <Icon name="file" />
                <span className="grow"><b className="file-line__name"><FileName>{doc.filename}</FileName></b><span className="muted small">{formatWhen(doc.created_at)}{doc.explanation ? ` · ${doc.explanation}` : ''}</span></span>
                <Status tone={status.tone} label={status.label} />
                <Button variant="secondary" onClick={() => onOpen(doc.id)}>פתיחה</Button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// ---------- aside ----------

function ProfitCard({ caseData, onChanged }: { caseData: CaseData; onChanged: () => Promise<void> }) {
  const { busy, error, run } = useAction();
  const notify = useToast();
  const profit = caseData.profit_agorot;
  const suggestions = caseData.suggestions ?? [];
  if (profit === null || profit === undefined || profit <= PROFIT_THRESHOLD_AGOROT || !suggestions.length) return null;

  async function add(kind: string, label: string) {
    const done = await run(() => casesApi.addRequirement(caseData.id, { kind, owner_identifier: caseData.client?.identifier ?? '' }));
    if (done) {
      notify(`${label} נוסף לרשימה.`);
      await onChanged();
    }
  }

  return (
    <section className="card card--padded profit-card" aria-labelledby="profit-title">
      <h2 id="profit-title">כדאי לבקש עוד הוצאות</h2>
      <p>הרווח השנתי <b>{formatShekels(profit)}</b>, מעל ₪70,000. אולי יש ללקוח אסמכתאות להוצאות האלה:</p>
      <ul className="profit-card__list">
        {suggestions.map(item => (
          <li key={item.kind}>
            <span className="grow">{item.label}</span>
            <Button variant="secondary" icon="plus" onClick={() => add(item.kind, item.label)} disabled={busy}>לרשימה</Button>
          </li>
        ))}
      </ul>
      {error && <Notice kind="error">{error}</Notice>}
      <p className="muted small">תזכורת של המשרד, לא קביעה לצורכי מס.{caseData.profit_source ? ` מקור הנתון: ${caseData.profit_source}.` : ''}</p>
    </section>
  );
}

function DetailsCard({ client, onSaved }: { client: ClientRecord; onSaved: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  return (
    <section className="card" aria-labelledby="details-title">
      <header className="card__header">
        <h2 id="details-title">פרטים</h2>
        {!editing && <Button variant="quiet" icon="edit" onClick={() => setEditing(true)}>עריכה</Button>}
      </header>
      <div className="card__body">
        {editing ? (
          <EditDetails client={client} onDone={async saved => { setEditing(false); if (saved) await onSaved(); }} />
        ) : (
          <dl className="details">
            <dt>בן/בת זוג</dt><dd>{client.partner_identifier || client.partner_name
              ? <>{client.partner_name || 'ללא שם'}{client.partner_identifier && <> · <span className="ltr">{client.partner_identifier}</span></>}</>
              : 'לא הוזן'}</dd>
            <dt>טלפון</dt><dd><span className="ltr">{client.phone ? formatPhone(client.phone) : 'לא הוזן'}</span></dd>
            <dt>מייל</dt><dd><span className="ltr">{client.email || 'לא הוזן'}</span></dd>
            <dt>עיסוק</dt><dd>{client.occupation || 'לא הוזן'}</dd>
            <dt>פעילות</dt><dd>{client.sector_label || sectorLabel(client.sector)}</dd>
            {client.license && <><dt>רישיון</dt><dd>{client.license}</dd></>}
          </dl>
        )}
      </div>
    </section>
  );
}

function EditDetails({ client, onDone }: { client: ClientRecord; onDone: (saved: boolean) => Promise<void> }) {
  const [form, setForm] = useState({ ...client, partner_identifier: client.partner_identifier ?? '', partner_name: client.partner_name ?? '' });
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const saved = await run(() =>
      clients.update(client.id, {
        version: client.version,
        name: form.name,
        phone: form.phone,
        email: form.email,
        occupation: form.occupation,
        sector: form.sector,
        entity_type: form.entity_type,
        license: form.license,
        partner_identifier: form.partner_identifier ?? '',
        partner_name: (form.partner_name ?? '').trim(),
      }),
    );
    if (saved) {
      notify('הפרטים נשמרו.');
      await onDone(true);
    }
  }

  return (
    <form className="stack" onSubmit={submit}>
      <TextField label="שם" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} required />
      <TextField label="טלפון" type="tel" dir="ltr" value={form.phone} onChange={e => setForm({ ...form, phone: e.target.value })} />
      <TextField label="מייל" type="email" dir="ltr" value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} />
      <TextField label="עיסוק" value={form.occupation} onChange={e => setForm({ ...form, occupation: e.target.value })} />
      <fieldset className="stack">
        <legend>בן/בת זוג (לא חובה)</legend>
        <p className="muted small">כשבתיק יש שני בני זוג: מסמכים עם מספר הזהות של בן/בת הזוג ישויכו לתיק הזה, על שם בן/בת הזוג.</p>
        <TextField label="שם בן/בת הזוג" value={form.partner_name ?? ''} onChange={e => setForm({ ...form, partner_name: e.target.value })} />
        <TextField label="ת״ז בן/בת הזוג" dir="ltr" inputMode="numeric" value={form.partner_identifier ?? ''}
          hint="9 ספרות. אפשר להשאיר ריק."
          onChange={e => setForm({ ...form, partner_identifier: e.target.value.replace(/\D/g, '').slice(0, 9) })} />
      </fieldset>
      <SelectField label="סוג הפעילות" value={form.sector} onChange={e => setForm({ ...form, sector: e.target.value as Sector })}>
        {SECTORS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </SelectField>
      <SelectField label="סוג" value={form.entity_type} onChange={e => setForm({ ...form, entity_type: e.target.value as EntityType })}>
        {ENTITY_TYPES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </SelectField>
      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button type="submit" variant="secondary" busy={busy}>שמירה</Button>
        <Button variant="quiet" onClick={() => void onDone(false)}>ביטול</Button>
      </div>
    </form>
  );
}

function ContactsCard({ clientId, contacts: list, onChanged }: { clientId: string; contacts: Contact[]; onChanged: () => Promise<void> }) {
  const [adding, setAdding] = useState(false);
  const notify = useToast();

  async function toggle(contact: Contact) {
    try {
      await clients.updateContact(contact.id, { active: !contact.active });
      notify(contact.active ? `הגישה של ${shortName(contact.name)} הושבתה.` : `הגישה של ${shortName(contact.name)} הופעלה שוב.`);
      await onChanged();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    }
  }

  return (
    <section className="card" aria-labelledby="contacts-title">
      <header className="card__header">
        <h2 id="contacts-title">אנשי קשר מורשים</h2>
        {!adding && <Button variant="quiet" icon="plus" onClick={() => setAdding(true)}>הוספה</Button>}
      </header>
      <div className="card__body stack">
        <p className="muted small">מי שרשום כאן יכול לשלוח מסמכים לתיק ולהיכנס לפורטל עם קוד לטלפון.</p>
        {list.length > 0 && (
          <ul className="contact-list">
            {list.map(contact => (
              <li key={contact.id} className={contact.active ? '' : 'contact--inactive'}>
                <span className="grow">
                  <b>{shortName(contact.name)}</b>
                  <span className="muted small ltr">{[contact.phone ? formatPhone(contact.phone) : '', contact.email].filter(Boolean).join('  ')}</span>
                  <span className="muted small">{!contact.active ? 'גישה מושבתת' : contact.can_view_documents ? 'שליחת מסמכים וצפייה בתיק' : 'שליחת מסמכים בלבד'}</span>
                </span>
                <Button variant="quiet" onClick={() => toggle(contact)}>{contact.active ? 'השבתה' : 'הפעלה'}</Button>
              </li>
            ))}
          </ul>
        )}
        {!list.length && !adding && <p className="muted">עוד אין אנשי קשר מורשים.</p>}
        {adding && <AddContact clientId={clientId} onDone={async added => { setAdding(false); if (added) await onChanged(); }} />}
      </div>
    </section>
  );
}

function AddContact({ clientId, onDone }: { clientId: string; onDone: (added: boolean) => Promise<void> }) {
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [canView, setCanView] = useState(true);
  const { busy, error, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const added = await run(() => clients.addContact(clientId, { name, phone: phone || undefined, email: email || undefined, can_view_documents: canView }));
    if (added) await onDone(true);
  }

  return (
    <form className="stack" onSubmit={submit}>
      <TextField label="שם" value={name} onChange={e => setName(e.target.value)} required autoFocus />
      <TextField label="טלפון נייד" type="tel" dir="ltr" value={phone} onChange={e => setPhone(e.target.value)} />
      <TextField label="מייל" type="email" dir="ltr" value={email} onChange={e => setEmail(e.target.value)} />
      <Checkbox label="גם צפייה במסמכים שבתיק" checked={canView} onChange={e => setCanView(e.target.checked)} />
      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button type="submit" variant="secondary" busy={busy} disabled={name.trim().length < 2 || (!phone.trim() && !email.trim())}>הוספה</Button>
        <Button variant="quiet" onClick={() => void onDone(false)}>ביטול</Button>
      </div>
    </form>
  );
}
