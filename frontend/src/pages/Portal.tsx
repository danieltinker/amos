import { useState, type ChangeEvent } from 'react';
import { cases as casesApi, isRetriable } from '../api';
import { Brand } from '../components/Brand';
import { FileName } from '../components/FileName';
import { Button, IconButton } from '../components/Button';
import { Dialog } from '../components/Dialog';
import { EmptyState } from '../components/EmptyState';
import { Icon } from '../components/Icon';
import { InlineReason } from '../components/InlineReason';
import { Notice } from '../components/Notice';
import { SampleFiles } from '../components/SampleFiles';
import { Status } from '../components/Status';
import { Tabs } from '../components/Tabs';
import { useToast } from '../components/Toast';
import { useApp } from '../lib/app';
import { PORTAL_DOCUMENT_STATUS, PORTAL_REQUIREMENT_STATUS, shortName } from '../lib/copy';
import { fileSize, formatWhen, newId } from '../lib/format';
import { messageOf, useAction, useLoad, usePolling } from '../lib/hooks';
import type { CaseData, Requirement } from '../types';

const OPEN = ['missing', 'needs_completion'];

const DEFAULT_HINTS: Record<string, string> = {
  '106': 'מקבלים מהמעסיק בסוף שנת המס, בדרך כלל עד סוף מרץ.',
  provident: 'אישור שנתי מחברת הביטוח, קרן הפנסיה או בית ההשקעות.',
  '867': 'אישור שנתי מהבנק על ריבית ורווחים. אפשר להוריד מאתר הבנק.',
  arnona: 'החשבון התקופתי מהעירייה, או אישור תשלום.',
};

export function Portal() {
  const { signOut } = useApp();
  const loaded = useLoad(() => casesApi.list(), []);
  const [selected, setSelected] = useState('');
  usePolling(() => void loaded.reload(), 10000);
  const list = loaded.data ?? [];
  const current = list.find(item => item.id === selected) ?? list[0];

  return (
    <div className="portal">
      <header className="portal__header">
        <Brand />
        <Button variant="quiet" icon="logout" onClick={() => void signOut()}>יציאה</Button>
      </header>
      <main id="main" className="portal__main">
        {loaded.error && <Notice kind="error">{loaded.error}</Notice>}
        {!loaded.data && !loaded.error && <p className="muted">טוענים את המסמכים שלכם…</p>}
        {loaded.data && !current && (
          <EmptyState icon="folder" title="עוד אין כאן תיק">כשהמשרד יפתח לכם תיק, תראו כאן מה צריך לשלוח.</EmptyState>
        )}
        {current && <PortalCase list={list} current={current} onSelect={setSelected} onChanged={loaded.reload} />}
        <footer className="portal__help">
          <Icon name="shield" size={18} />
          <p>רק מי שהמשרד אישר יכול לראות את המסמכים האלה. שאלה? פנו למשרד בטלפון או בוואטסאפ.</p>
        </footer>
      </main>
    </div>
  );
}

function tabLabel(item: CaseData, list: CaseData[]): string {
  const manyPeople = new Set(list.map(c => c.client_id)).size > 1;
  return manyPeople ? `${shortName(item.name)} ${item.year}` : String(item.year);
}

function PortalCase({ list, current, onSelect, onChanged }: { list: CaseData[]; current: CaseData; onSelect: (id: string) => void; onChanged: () => Promise<void> }) {
  const { catalog } = useApp();
  const [uploading, setUploading] = useState(false);
  const open = current.requirements.filter(r => OPEN.includes(r.status));
  const arrived = current.requirements.filter(r => !OPEN.includes(r.status));
  const hints = Object.fromEntries(catalog.map(entry => [entry.id, entry.hint]));
  const firstName = shortName(current.name).split(' ')[0];
  const arrivedCount = current.requirements.filter(r => r.status === 'received' || r.status === 'approved').length;

  return (
    <>
      <div className="portal__hello">
        <h1>שלום, {firstName}</h1>
        <p className="muted">מה צריך לשלוח למשרד לשנת המס {current.year}.</p>
      </div>
      {list.length > 1 && (
        <Tabs idPrefix="portal-case" label="תיק" variant="segmented" value={current.id} onChange={onSelect} items={list.map(item => ({ id: item.id, label: tabLabel(item, list) }))} />
      )}

      <section className={'portal-summary' + (open.length ? '' : ' portal-summary--done')} aria-live="polite">
        <span className="portal-summary__icon"><Icon name={open.length ? 'file' : 'arrowDown'} size={28} /></span>
        <div className="grow">
          <h2>{open.length ? (open.length === 1 ? 'נשאר מסמך אחד לשלוח' : `נשארו ${open.length} מסמכים לשלוח`) : 'כל המסמכים הגיעו למשרד. תודה!'}</h2>
          <p>{open.length ? `${arrivedCount} מתוך ${current.total} כבר הגיעו.` : 'המשרד יבדוק אותם ויחזור אליכם אם חסר משהו.'}</p>
        </div>
        {current.total > 0 && <progress max={current.total} value={arrivedCount} aria-label={`${arrivedCount} מתוך ${current.total} הגיעו`} />}
      </section>

      {!current.closed && (
        <Button large full icon="camera" onClick={() => setUploading(true)}>צילום או העלאת מסמכים</Button>
      )}
      <p className="muted small portal__tip">אפשר לשלוח כמה מסמכים יחד, ואפשר גם לא לדעת איזה מסמך זה. המשרד ישייך אותו.</p>

      {open.length > 0 && (
        <section aria-labelledby="portal-open">
          <h2 id="portal-open" className="portal__section-title">מה עוד צריך</h2>
          <ul className="portal-reqs">
            {open.map(r => (
              <PortalRequirement
                key={r.id}
                requirement={r}
                hint={hints[r.kind] || DEFAULT_HINTS[r.kind] || ''}
                onUpload={() => setUploading(true)}
                onAsked={onChanged}
              />
            ))}
          </ul>
        </section>
      )}

      {arrived.length > 0 && (
        <section aria-labelledby="portal-arrived">
          <h2 id="portal-arrived" className="portal__section-title">מה כבר הגיע</h2>
          <ul className="portal-reqs portal-reqs--done">
            {arrived.map(r => {
              const status = PORTAL_REQUIREMENT_STATUS[r.status];
              return (
                <li key={r.id} className="portal-req">
                  <div className="row-between"><b>{r.label}</b><Status tone={status.tone} label={status.label} /></div>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {current.documents.length > 0 && (
        <section aria-labelledby="portal-sent">
          <h2 id="portal-sent" className="portal__section-title">קבצים שהגיעו לתיק</h2>
          <ul className="receipts">
            {current.documents.map(doc => (
              <li key={doc.id}>
                <Icon name="file" />
                <span className="grow"><b className="file-line__name"><FileName>{doc.filename}</FileName></b><span className="muted small">{formatWhen(doc.created_at)}</span></span>
                <span className="small">{PORTAL_DOCUMENT_STATUS[doc.status]}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {uploading && <PortalUpload caseData={current} onClose={() => { setUploading(false); void onChanged(); }} />}
    </>
  );
}

function PortalRequirement({ requirement, hint, onUpload, onAsked }: { requirement: Requirement; hint: string; onUpload: () => void; onAsked: () => Promise<void> }) {
  const [writing, setWriting] = useState(false);
  const { busy, error, run } = useAction();
  const notify = useToast();
  const status = PORTAL_REQUIREMENT_STATUS[requirement.status];
  const asked = requirement.pending_client_request ?? null;

  async function send(reason: string) {
    const done = await run(() => casesApi.notRequired(requirement.id, requirement.version, reason));
    if (done) {
      notify('העברנו את ההודעה למשרד. הם יחזרו אליכם אם צריך.');
      setWriting(false);
      await onAsked();
    }
  }

  return (
    <li className="portal-req">
      <div className="row-between"><h3>{requirement.label}</h3><Status tone={status.tone} label={status.label} /></div>
      {hint && <p className="muted">{hint}</p>}
      {requirement.status === 'needs_completion' && requirement.reason && <Notice kind="warn">המשרד ביקש: {requirement.reason}</Notice>}
      {requirement.status === 'missing' && requirement.reason && !asked && <p className="portal-req__note">הערה מהמשרד: {requirement.reason}</p>}
      {asked && (
        <p className="small portal-req__asked">
          <Icon name="check" size={16} />
          <span>ביקשתם מהמשרד לבדוק: "{asked.text}" ({formatWhen(asked.at)}). המשרד יחזור אליכם.</span>
        </p>
      )}
      {error && <Notice kind="error">{error}</Notice>}
      {writing ? (
        <InlineReason
          label="ספרו למשרד בקצרה"
          confirmLabel="שליחה למשרד"
          quickReasons={['אין לי את המסמך', 'לא עבדתי השנה במקום הזה', 'לא ברור לי איפה להשיג אותו']}
          onConfirm={send}
          onCancel={() => setWriting(false)}
          busy={busy}
        />
      ) : (
        <div className="row">
          <Button variant="secondary" icon="upload" onClick={onUpload}>העלאה</Button>
          {!asked && <Button variant="quiet" onClick={() => setWriting(true)}>אין לי / צריך עזרה</Button>}
        </div>
      )}
    </li>
  );
}

type UploadState = 'selected' | 'uploading' | 'stored' | 'failed';

interface UploadItem {
  key: string;
  file: File;
  state: UploadState;
  progress: number;
  duplicate: boolean;
  error: string;
  /** False when sending again cannot help (wrong type, too large). */
  retriable?: boolean;
}

function uploadSummary(items: UploadItem[]): { kind: 'info' | 'warn'; text: string } | null {
  const stored = items.filter(i => i.state === 'stored').length;
  const failed = items.filter(i => i.state === 'failed').length;
  if (!stored && !failed) return null;
  if (!failed) return { kind: 'info', text: stored === 1 ? 'קיבלנו את הקובץ. הוא ממתין לבדיקת המשרד. אין צורך לשלוח שוב.' : `קיבלנו ${stored} קבצים. הם ממתינים לבדיקת המשרד. אין צורך לשלוח שוב.` };
  const storedText = stored === 1 ? 'קובץ אחד התקבל' : `${stored} קבצים התקבלו`;
  const canRetry = items.some(i => i.state === 'failed' && i.retriable !== false);
  const failedCount = failed === 1 ? 'קובץ אחד לא הועלה' : `${failed} קבצים לא הועלו`;
  const failedText = canRetry ? `${failedCount} — אפשר לנסות שוב.` : `${failedCount}. הסיבה כתובה ליד הקובץ.`;
  return { kind: 'warn', text: stored ? `${storedText}. ${failedText}` : failedText };
}

function PortalUpload({ caseData, onClose }: { caseData: CaseData; onClose: () => void }) {
  const { config } = useApp();
  const [items, setItems] = useState<UploadItem[]>([]);
  const [running, setRunning] = useState(false);

  function add(files: File[]) {
    setItems(list => [...list, ...files.map(file => ({ key: newId(), file, state: 'selected' as UploadState, progress: 0, duplicate: false, error: '' }))]);
  }

  function onPick(event: ChangeEvent<HTMLInputElement>) {
    add(Array.from(event.target.files ?? []));
    event.target.value = '';
  }

  function update(key: string, patch: Partial<UploadItem>) {
    setItems(list => list.map(item => (item.key === key ? { ...item, ...patch } : item)));
  }

  async function send() {
    setRunning(true);
    for (const item of items.filter(i => i.state === 'selected' || (i.state === 'failed' && i.retriable !== false))) {
      if (item.file.size > 20 * 1024 * 1024) {
        update(item.key, { state: 'failed', error: 'הקובץ גדול מ־20 MB. אפשר לצלם שוב, או לשלוח קובץ קטן יותר.', retriable: false });
        continue;
      }
      update(item.key, { state: 'uploading', progress: 0, error: '' });
      try {
        const result = await casesApi.upload(caseData.id, item.file, item.key, item.file.name, progress => update(item.key, { progress }));
        update(item.key, { state: 'stored', progress: 100, duplicate: result.duplicate });
      } catch (problem) {
        update(item.key, { state: 'failed', error: messageOf(problem), retriable: isRetriable(problem) });
      }
    }
    setRunning(false);
  }

  const pending = items.filter(i => i.state === 'selected' || (i.state === 'failed' && i.retriable !== false)).length;
  const summary = uploadSummary(items);
  const anyFailed = items.some(i => i.state === 'failed' && i.retriable !== false);

  return (
    <Dialog
      title="שליחת מסמכים למשרד"
      onClose={onClose}
      locked={running}
      footer={
        <>
          {pending > 0 && (
            <Button large onClick={send} busy={running} icon="upload">{anyFailed ? 'ניסיון חוזר' : pending === 1 ? 'שליחת הקובץ' : `שליחת ${pending} קבצים`}</Button>
          )}
          <Button variant={pending ? 'quiet' : 'primary'} large={!pending} onClick={onClose} disabled={running}>{summary ? 'סיום' : 'ביטול'}</Button>
        </>
      }
    >
      <div className="stack">
        <div className="portal-pickers">
          <label className="picker">
            <Icon name="camera" size={28} />
            <b>צילום</b>
            <input type="file" accept="image/*" capture="environment" className="visually-hidden" onChange={onPick} disabled={running} />
          </label>
          <label className="picker">
            <Icon name="file" size={28} />
            <b>בחירת קבצים</b>
            <input type="file" multiple accept="application/pdf,image/jpeg,image/png" className="visually-hidden" onChange={onPick} disabled={running} />
          </label>
        </div>
        <p className="muted small">PDF, JPG או PNG, עד 20 MB לקובץ. מסמך של כמה עמודים: צלמו כל עמוד.</p>
        {config.environment === 'test' && <SampleFiles onAdd={add} />}

        {items.length > 0 && (
          <ul className="result-list" aria-live="polite">
            {items.map(item => (
              <li key={item.key} className={'result-line result-line--' + (item.state === 'stored' ? 'ok' : item.state === 'failed' ? 'fail' : item.state === 'uploading' ? 'busy' : 'neutral')}>
                <span className="result-line__icon" aria-hidden="true">{item.state === 'uploading' ? <span className="spinner" /> : <Icon name={item.state === 'failed' ? 'alert' : item.state === 'stored' ? 'check' : 'file'} />}</span>
                <span className="grow">
                  <b className="file-line__name"><FileName>{item.file.name}</FileName></b>
                  <span className="result-line__text">
                    {item.state === 'selected' && fileSize(item.file.size)}
                    {item.state === 'uploading' && `שולחים… ${item.progress}%`}
                    {item.state === 'stored' && (item.duplicate ? 'הקובץ הזה כבר הגיע קודם. אין צורך לשלוח שוב.' : 'התקבל במשרד')}
                    {item.state === 'failed' && item.error}
                  </span>
                  {item.state === 'uploading' && <progress max={100} value={item.progress} aria-label={'התקדמות ' + item.file.name} />}
                </span>
                {item.state === 'selected' && <IconButton icon="close" label={'הסרת ' + item.file.name} onClick={() => setItems(list => list.filter(i => i.key !== item.key))} />}
              </li>
            ))}
          </ul>
        )}
        {summary && <Notice kind={summary.kind}>{summary.text}</Notice>}
      </div>
    </Dialog>
  );
}
