import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { documents, intake, isRetriable } from '../api';
import { FileName } from '../components/FileName';
import { Button, IconButton } from '../components/Button';
import { ClientPicker } from '../components/ClientPicker';
import { Dialog } from '../components/Dialog';
import { Checkbox, SelectField, TextField } from '../components/Field';
import { Icon, type IconName } from '../components/Icon';
import { Notice } from '../components/Notice';
import { SampleFiles } from '../components/SampleFiles';
import { useApp } from '../lib/app';
import { shortName } from '../lib/copy';
import { suggestionPhrase, whatOf } from '../lib/describe';
import { DocumentPanel } from './DocumentPanel';
import { CURRENT_TAX_YEAR, fileSize, newId, yearChoices } from '../lib/format';
import { messageOf } from '../lib/hooks';
import type { ClientRef, DocumentDetail, ManualChannel, UploadResponse } from '../types';

type Step = 'channel' | 'files' | 'results';

type LineState = 'waiting' | 'uploading' | 'saved' | 'reading' | 'done' | 'failed' | 'skipped';

interface Line {
  key: string;
  file: File | null;
  name: string;
  state: LineState;
  progress: number;
  error: string;
  documentId: string;
  duplicate: boolean;
  duplicateOf?: UploadResponse['duplicate_of'];
  /** False when trying again cannot help (wrong type, too large, empty). */
  retriable?: boolean;
  detail: DocumentDetail | null;
  /** For attachments that came out of a saved email. */
  fromEmail?: string;
}

const CHANNELS: { id: ManualChannel; arrived: string; label: string; hint: string; icon: IconName }[] = [
  { id: 'email', arrived: 'הגיעו במייל', label: 'במייל', hint: 'קבצים ששמרתם מהמייל, או ההודעה כולה', icon: 'mail' },
  { id: 'whatsapp', arrived: 'הגיעו בוואטסאפ', label: 'בוואטסאפ', hint: 'תמונות ומסמכים ששמרתם מהשיחה', icon: 'whatsapp' },
  { id: 'paper', arrived: 'נמסרו במשרד', label: 'נמסרו במשרד', hint: 'מסמכים שסרקתם או צילמתם במשרד', icon: 'paper' },
];

const FILE_LIMIT_MB = 20;
const EMAIL_LIMIT_MB = 25;

const ACCEPT_FILES = 'application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png';
const ACCEPT_EMAIL = ACCEPT_FILES + ',message/rfc822,.eml';

function isEmailFile(file: File): boolean {
  return file.name.toLowerCase().endsWith('.eml') || file.type === 'message/rfc822';
}

function lineFor(file: File): Line {
  return { key: newId(), file, name: file.name, state: 'waiting', progress: 0, error: '', documentId: '', duplicate: false, detail: null };
}

interface AddDocumentsProps {
  initialFiles?: File[];
  presetClient?: ClientRef | null;
  presetYear?: number;
  /** The line on the client page the upload was started from. */
  presetRequirementId?: string;
  onClose: () => void;
}

export function AddDocuments({ initialFiles = [], presetClient = null, presetYear, presetRequirementId, onClose }: AddDocumentsProps) {
  // From a line on the client page the files are usually on paper in hand: skip straight to the files.
  const [step, setStep] = useState<Step>(presetRequirementId ? 'files' : 'channel');
  const [channel, setChannel] = useState<ManualChannel>('paper');
  const [lines, setLines] = useState<Line[]>(() => initialFiles.map(lineFor));
  const [sender, setSender] = useState('');
  const [knowOwner, setKnowOwner] = useState(Boolean(presetClient));
  const [client, setClient] = useState<ClientRef | null>(presetClient);
  const [year, setYear] = useState(presetYear ?? CURRENT_TAX_YEAR);
  const [running, setRunning] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  function update(key: string, patch: Partial<Line>) {
    setLines(list => list.map(line => (line.key === key ? { ...line, ...patch } : line)));
  }

  function chooseChannel(id: ManualChannel) {
    setChannel(id);
    setStep('files');
  }

  async function watchAnalysis(key: string, documentId: string) {
    update(key, { state: 'reading' });
    for (let attempt = 0; attempt < 40 && alive.current; attempt++) {
      try {
        const detail = await documents.detail(documentId);
        if (detail.status !== 'queued') {
          update(key, { state: 'done', detail });
          return;
        }
      } catch {
        // Keep waiting; the file is already saved.
      }
      await new Promise(resolve => window.setTimeout(resolve, 1500));
    }
    update(key, { state: 'saved' });
  }

  async function sendEmail(line: Line) {
    const result = await intake.emailFile(line.file!, line.key, progress => update(line.key, { progress }));
    const subject = result.message.subject || 'הודעה בלי נושא';
    const extra: Line[] = result.documents.map(({ document, duplicate }) => ({
      key: newId(), file: null, name: document.filename, state: 'saved', progress: 100, error: '',
      documentId: document.id, duplicate, detail: null, fromEmail: subject,
    }));
    const skipped: Line[] = result.skipped.map(item => ({
      key: newId(), file: null, name: item.filename, state: 'skipped', progress: 0, error: item.detail || 'המערכת לא קוראת קבצים מהסוג הזה.',
      documentId: '', duplicate: false, detail: null, fromEmail: subject,
    }));
    if (!extra.length && !skipped.length) {
      update(line.key, { state: 'failed', error: 'לא מצאנו בהודעה קבצים לשמירה.', retriable: false });
      return;
    }
    setLines(list => list.flatMap(item => (item.key === line.key ? [...extra, ...skipped] : [item])));
    for (const item of extra) if (!item.duplicate) void watchAnalysis(item.key, item.documentId);
  }

  async function sendFile(line: Line) {
    const result = await intake.upload({
      file: line.file!,
      uploadId: line.key,
      channel,
      sender: sender.trim() || undefined,
      clientId: knowOwner && client ? client.id : undefined,
      year: knowOwner && client ? year : undefined,
      requirementId: knowOwner && client && client.id === presetClient?.id && year === presetYear ? presetRequirementId : undefined,
      onProgress: progress => update(line.key, { progress }),
    });
    update(line.key, { state: 'saved', progress: 100, documentId: result.document.id, duplicate: result.duplicate, duplicateOf: result.duplicate_of ?? null });
    if (!result.duplicate) void watchAnalysis(line.key, result.document.id);
  }

  async function sendOne(line: Line) {
    const limit = isEmailFile(line.file!) ? EMAIL_LIMIT_MB : FILE_LIMIT_MB;
    if (line.file!.size > limit * 1024 * 1024) {
      update(line.key, { state: 'failed', error: `הקובץ גדול מ־${limit} MB, ולכן לא נשלח. אפשר לבקש מהשולח קובץ קטן יותר.`, retriable: false });
      return;
    }
    update(line.key, { state: 'uploading', error: '', progress: 0 });
    try {
      if (isEmailFile(line.file!)) await sendEmail(line);
      else await sendFile(line);
    } catch (problem) {
      update(line.key, { state: 'failed', error: messageOf(problem), retriable: isRetriable(problem) });
    }
  }

  async function sendAll() {
    setStep('results');
    setRunning(true);
    for (const line of lines.filter(item => item.state === 'waiting')) await sendOne(line);
    setRunning(false);
  }

  async function retry(line: Line) {
    setRunning(true);
    await sendOne(line);
    setRunning(false);
  }

  function addMore() {
    setLines([]);
    setStep('files');
  }

  const [openLine, setOpenLine] = useState('');
  const openDetail = lines.find(line => line.key === openLine && line.documentId);

  async function refreshLine(key: string, documentId: string) {
    try {
      update(key, { detail: await documents.detail(documentId) });
    } catch {
      // The line keeps its last known state.
    }
  }

  const waiting = lines.filter(line => line.state === 'waiting').length;
  const canSend = waiting > 0 && (!knowOwner || client !== null);

  const footer =
    step === 'files' ? (
      <>
        <Button onClick={sendAll} disabled={!canSend} icon="upload">
          {waiting === 1 ? 'שמירת המסמך' : waiting ? `שמירת ${waiting} מסמכים` : 'שמירה'}
        </Button>
        <Button variant="quiet" onClick={() => setStep('channel')}>חזרה</Button>
      </>
    ) : step === 'results' ? (
      <>
        <Button onClick={onClose} disabled={running}>סיום</Button>
        <Button variant="secondary" onClick={addMore} disabled={running} icon="plus">הוספת מסמכים נוספים</Button>
      </>
    ) : undefined;

  return (
    <Dialog title="הוספת מסמכים" onClose={onClose} size="wide" footer={footer} locked={running}>
      {step === 'channel' && <ChannelStep onChoose={chooseChannel} fileCount={lines.length} />}
      {step === 'files' && (
        <FilesStep
          channel={channel}
          lines={lines}
          onAdd={files => setLines(list => [...list, ...files.map(lineFor)])}
          onRemove={key => setLines(list => list.filter(line => line.key !== key))}
          sender={sender}
          setSender={setSender}
          knowOwner={knowOwner}
          setKnowOwner={setKnowOwner}
          client={client}
          setClient={setClient}
          year={year}
          setYear={setYear}
          onChangeChannel={() => setStep('channel')}
        />
      )}
      {step === 'results' && <ResultsStep lines={lines} running={running} onRetry={retry} onOpen={line => setOpenLine(line.key)} chosenLine={presetRequirementId} />}
      {openDetail && (
        <DocumentPanel
          id={openDetail.duplicateOf?.document_id ?? openDetail.documentId}
          focus="client"
          onClose={() => setOpenLine('')}
          onChanged={() => void refreshLine(openDetail.key, openDetail.documentId)}
        />
      )}
    </Dialog>
  );
}

function ChannelStep({ onChoose, fileCount }: { onChoose: (id: ManualChannel) => void; fileCount: number }) {
  return (
    <div className="stack">
      <div>
        <h3 className="step-title">איך המסמכים הגיעו?</h3>
        {fileCount > 0 && <p className="muted">{fileCount === 1 ? 'קובץ אחד מוכן להוספה.' : `${fileCount} קבצים מוכנים להוספה.`}</p>}
      </div>
      <div className="tiles">
        {CHANNELS.map((item, index) => (
          <button key={item.id} type="button" className="tile" onClick={() => onChoose(item.id)} data-autofocus={index === 0 ? true : undefined}>
            <span className="tile__icon"><Icon name={item.icon} size={30} /></span>
            <b>{item.label}</b>
            <span className="muted small">{item.hint}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

interface FilesStepProps {
  channel: ManualChannel;
  lines: Line[];
  onAdd: (files: File[]) => void;
  onRemove: (key: string) => void;
  sender: string;
  setSender: (value: string) => void;
  knowOwner: boolean;
  setKnowOwner: (value: boolean) => void;
  client: ClientRef | null;
  setClient: (value: ClientRef | null) => void;
  year: number;
  setYear: (value: number) => void;
  onChangeChannel: () => void;
}

function FilesStep(props: FilesStepProps) {
  const { channel, lines, onAdd, onRemove } = props;
  const [over, setOver] = useState(false);
  const chosen = CHANNELS.find(item => item.id === channel)!;
  const { config } = useApp();

  function onPick(event: ChangeEvent<HTMLInputElement>) {
    onAdd(Array.from(event.target.files ?? []));
    event.target.value = '';
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    setOver(false);
    onAdd(Array.from(event.dataTransfer.files));
  }

  return (
    <div className="stack">
      <p className="chosen-channel"><Icon name={chosen.icon} /> {chosen.arrived} <Button variant="quiet" onClick={props.onChangeChannel}>שינוי</Button></p>
      <label className={'dropzone' + (over ? ' dropzone--over' : '')} onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop}>
        <Icon name="upload" size={32} />
        <b>גררו לכאן קבצים, או לחצו לבחירה</b>
        <span className="muted small">
          PDF, JPG או PNG, עד 20 MB לקובץ{channel === 'email' ? '. אפשר גם הודעת מייל שמורה (‎.eml) עם כל הקבצים המצורפים.' : '.'}
        </span>
        <input type="file" multiple accept={channel === 'email' ? ACCEPT_EMAIL : ACCEPT_FILES} onChange={onPick} className="visually-hidden" data-autofocus />
      </label>
      {config.environment === 'test' && <SampleFiles onAdd={onAdd} />}

      {lines.length > 0 && (
        <ul className="file-list" aria-label="קבצים שנבחרו">
          {lines.map(line => (
            <li key={line.key} className="file-line">
              <Icon name={line.file && isEmailFile(line.file) ? 'mail' : 'file'} />
              <span className="grow"><b className="file-line__name"><FileName>{line.name}</FileName></b> {line.file && <span className="muted small">{fileSize(line.file.size)}</span>}</span>
              <IconButton icon="close" label={'הסרת ' + line.name} onClick={() => onRemove(line.key)} />
            </li>
          ))}
        </ul>
      )}

      {channel !== 'paper' && (
        <TextField
          label="מי שלח? (מייל או טלפון)"
          hint="לא חובה. עוזר למערכת לזהות של מי המסמך, אבל לא מספיק לבד."
          value={props.sender}
          onChange={e => props.setSender(e.target.value)}
          dir="ltr"
          autoComplete="off"
        />
      )}

       <Checkbox label="ידוע של מי המסמכים" checked={props.knowOwner} onChange={e => props.setKnowOwner(e.target.checked)} />
      {props.knowOwner && (
        <div className="field-grid owner-grid">
          <ClientPicker label="הלקוח" value={props.client} onChange={props.setClient} autoFocus={!props.client} />
          <SelectField label="שנת מס" value={props.year} onChange={e => props.setYear(Number(e.target.value))}>
            {yearChoices().map(y => <option key={y} value={y}>{y}</option>)}
          </SelectField>
        </div>
      )}
    </div>
  );
}

function resultText(line: Line): { text: string; tone: 'ok' | 'wait' | 'busy' | 'fail' | 'neutral' } {
  switch (line.state) {
    case 'waiting':
      return { text: 'ממתין לשמירה', tone: 'neutral' };
    case 'uploading':
      return { text: `שומרים… ${line.progress}%`, tone: 'busy' };
    case 'saved':
      return line.duplicate ? { text: duplicateText(line.duplicateOf), tone: 'neutral' } : { text: 'נשמר ✓', tone: 'wait' };
    case 'reading':
      return { text: 'נשמר ✓ · קוראים את המסמך…', tone: 'busy' };
    case 'skipped':
      return { text: `לא נשמר: ${line.error}`, tone: 'neutral' };
    case 'failed':
      return { text: line.error || 'הקובץ לא נשמר.', tone: 'fail' };
    case 'done':
      return describeDone(line.detail!);
  }
}

/** The upload was started from one line: say whether the document landed there. */
function lineResult(detail: DocumentDetail, requirementId: string): { text: string; tone: 'ok' | 'wait' } {
  if (detail.requirement_id === requirementId) {
    return { text: `נכנס לשורה שבחרתם: ${detail.requirement_label ?? detail.kind_label ?? 'המסמך'} · מחכה לבדיקה`, tone: 'ok' };
  }
  const why = detail.identity_warning?.text || detail.explanation;
  return { text: `נשמר ✓ · לא נכנס לשורה שבחרתם${why ? `: ${why}` : ''} · מחכה לשיוך שלך`, tone: 'wait' };
}

function duplicateText(where: Line['duplicateOf']): string {
  if (!where) return 'הקובץ הזה כבר התקבל קודם. לא נשמר פעם שנייה.';
  const place = where.client ? `בתיק של ${shortName(where.client.name)}${where.year ? ` לשנת ${where.year}` : ''}` : 'בדואר הנכנס';
  return `הקובץ הזה כבר התקבל קודם, והוא ${place}. לא נשמר פעם שנייה.`;
}

function describeDone(detail: DocumentDetail): { text: string; tone: 'ok' | 'wait' } {
  if (detail.client && detail.requirement_id) {
    const parts = ['זוהה: ' + (detail.kind_label ?? 'מסמך'), shortName(detail.client.name)];
    if (detail.year) parts.push(String(detail.year));
    parts.push('שויך לתיק');
    return { text: parts.join(' · '), tone: 'ok' };
  }
  const suggestion = detail.suggestion;
  if (detail.identity_warning) return { text: `נשמר ✓ · ${detail.identity_warning.text} · מחכה לאישור שלך`, tone: 'wait' };
  if (suggestion?.action === 'slot_taken') return { text: `נשמר ✓ · כבר יש בתיק ${suggestionPhrase(suggestion)} · מחכה להחלטה שלך`, tone: 'wait' };
  if (suggestion && Array.isArray(suggestion.candidates) && suggestion.candidates.length === 0 && suggestion.hints?.length) {
    return { text: 'נשמר ✓ · לא נמצאה במסמך ת״ז של לקוח · מחכה לשיוך שלך', tone: 'wait' };
  }
  if (suggestion?.client) {
    return { text: `נראה כמו ${suggestionPhrase(suggestion)} · מחכה לאישור שלך`, tone: 'wait' };
  }
  if (detail.status === 'restricted') return { text: 'נשמר ✓ · מחכה לאישור שלך', tone: 'wait' };
  if (suggestion?.action === 'new_client' && suggestion.owner_identifier) {
    return { text: `נשמר ✓ · ת״ז ${suggestion.owner_identifier} לא ברשימת הלקוחות · מחכה לשיוך שלך`, tone: 'wait' };
  }
  const guess = suggestion?.kind ? ` · נראה כמו ${whatOf(suggestion)}` : '';
  return { text: 'נשמר ✓ · מחכה לשיוך שלך' + guess, tone: 'wait' };
}

function countText(n: number, one: string, many: string): string {
  return n === 1 ? one : `${n} ${many}`;
}

/** New documents, copies and failures are counted separately. */
function resultsHeading(lines: Line[]): string {
  const fresh = lines.filter(line => ['saved', 'reading', 'done'].includes(line.state) && !line.duplicate).length;
  const copies = lines.filter(line => line.duplicate).length;
  const failed = lines.filter(line => line.state === 'failed');
  const retriable = failed.filter(line => line.retriable !== false && line.file).length;
  const parts: string[] = [];
  if (fresh) parts.push(fresh === 1 ? 'נשמר מסמך חדש אחד.' : `נשמרו ${fresh} מסמכים חדשים.`);
  if (copies) parts.push(`${countText(copies, 'קובץ אחד', 'קבצים')} כבר ${copies === 1 ? 'התקבל' : 'התקבלו'} קודם.`);
  if (failed.length) parts.push(`${countText(failed.length, 'קובץ אחד לא נשמר', 'קבצים לא נשמרו')}.`);
  if (retriable) parts.push(retriable === 1 ? 'אפשר לנסות שוב את הקובץ המסומן.' : 'אפשר לנסות שוב את הקבצים המסומנים.');
  return parts.join(' ') || 'לא נשמרו מסמכים.';
}

function ResultsStep({ lines, running, onRetry, onOpen, chosenLine }: { lines: Line[]; running: boolean; onRetry: (line: Line) => void; onOpen: (line: Line) => void; chosenLine?: string }) {
  return (
    <div className="stack">
      <h3 className="step-title" aria-live="polite">{running ? 'שומרים את המסמכים…' : resultsHeading(lines)}</h3>
      <ul className="result-list" aria-live="polite" aria-relevant="additions text">
        {lines.map(line => {
          const result = chosenLine && line.state === 'done' && line.detail ? lineResult(line.detail, chosenLine) : resultText(line);
          return (
            <li key={line.key} className={'result-line result-line--' + result.tone}>
              <span className="result-line__icon" aria-hidden="true">
                {result.tone === 'busy' ? <span className="spinner" /> : <Icon name={result.tone === 'fail' ? 'alert' : result.tone === 'ok' ? 'folder' : 'file'} />}
              </span>
              <span className="grow">
                <b className="file-line__name"><FileName>{line.name}</FileName></b>
                {line.fromEmail && <span className="muted small"> מתוך המייל "{line.fromEmail}"</span>}
                <span className="result-line__text">{result.text}</span>
                {line.state === 'uploading' && <progress max={100} value={line.progress} aria-label={'התקדמות ' + line.name} />}
              </span>
              {((line.state === 'done' && line.detail && !line.detail.requirement_id) || (line.duplicate && line.duplicateOf)) && (
                <Button variant="secondary" onClick={() => onOpen(line)}>פתיחה</Button>
              )}
              {line.state === 'failed' && line.file && line.retriable !== false && (
                <Button variant="secondary" icon="refresh" onClick={() => onRetry(line)} disabled={running}>ניסיון חוזר</Button>
              )}
            </li>
          );
        })}
      </ul>
      {!running && lines.some(line => line.state === 'done' && line.detail?.requirement_id) && (
        <Notice kind="info">מסמך ששויך לתיק עדיין מחכה לבדיקה ולאישור סופי בלשונית "לבדיקה ואישור".</Notice>
      )}
    </div>
  );
}
