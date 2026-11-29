import { useState } from 'react';
import { cases as casesApi, simulator } from '../../api';
import { Button } from '../../components/Button';
import { SelectField } from '../../components/Field';
import { Notice } from '../../components/Notice';
import { Status } from '../../components/Status';
import { useToast } from '../../components/Toast';
import { shortName, type Tone } from '../../lib/copy';
import { CURRENT_TAX_YEAR, newId } from '../../lib/format';
import { messageOf, useAction, useLoad } from '../../lib/hooks';
import type { CaseData, Packet } from '../../types';

const PACKET_STATUS: Record<string, { tone: Tone; label: string }> = {
  prepared: { tone: 'received', label: 'מוכנה, מחכה לאישור' },
  approved: { tone: 'attention', label: 'אושרה, עוד לא הורצה' },
  stale: { tone: 'missing', label: 'התיק השתנה, צריך להכין מחדש' },
  verified: { tone: 'approved', label: 'הורצה ונבדקה' },
  unknown_outcome: { tone: 'attention', label: 'לא ידוע אם הצליחה, צריך לבדוק שוב' },
};

const SENDERS = [
  ['972500000001', 'מאיה לוי (מספר מוכר)'],
  ['972500000003', 'דנה רז (מוכרת, תיק אחר)'],
  ['972500009999', 'מספר לא מוכר'],
];

/** Test-environment tools: synthetic WhatsApp messages, processing, sample files and the Liram simulator. */
export function TestTools() {
  return (
    <div className="stack">
      <div>
        <h2 className="section-title">כלי בדיקה</h2>
        <p className="muted">רק בסביבת הבדיקה. הכלים כאן משתמשים במסמכי דוגמה, ולא שולחים דבר לאף אחד.</p>
      </div>
      <WhatsAppTest />
      <LiramTest />
    </div>
  );
}

function WhatsAppTest() {
  const fixtures = useLoad(() => simulator.fixtures(), []);
  const [fixture, setFixture] = useState('provident');
  const [sender, setSender] = useState(SENDERS[0][0]);
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function send() {
    const result = await run(() => simulator.whatsapp(fixture, sender));
    if (result) notify(result.duplicate ? 'ההודעה הזו כבר התקבלה קודם.' : 'הודעת בדיקה התקבלה. היא תופיע בדואר הנכנס.');
  }

  async function processNow() {
    const result = await run(() => simulator.processJobs());
    if (result) notify(result.processed ? (result.processed === 1 ? 'נקרא מסמך אחד.' : `נקראו ${result.processed} מסמכים.`) : 'אין מסמכים שמחכים לקריאה.');
  }

  return (
    <section className="card card--padded stack">
      <h3>הודעת וואטסאפ לדוגמה</h3>
      <p className="muted">מדמה מסמך שמגיע בוואטסאפ, דרך אותו מסלול קליטה. לא נשלחת הודעה לאף אחד.</p>
      <div className="field-grid">
        <SelectField label="מסמך" value={fixture} onChange={e => setFixture(e.target.value)}>
          {(fixtures.data ?? []).map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </SelectField>
        <SelectField label="מאיזה מספר" value={sender} onChange={e => setSender(e.target.value)}>
          {SENDERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </SelectField>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button variant="secondary" onClick={send} busy={busy}>קבלת הודעת בדיקה</Button>
        <Button variant="quiet" onClick={processNow} disabled={busy}>לקרוא עכשיו מסמכים שמחכים</Button>
      </div>
    </section>
  );
}

async function loadLiram() {
  const [packets, yearCases] = await Promise.all([simulator.packets(), casesApi.list(CURRENT_TAX_YEAR)]);
  return { packets, yearCases };
}

function LiramTest() {
  const loaded = useLoad(loadLiram, []);
  const [caseId, setCaseId] = useState('');
  const { busy, error, run } = useAction();
  const notify = useToast();
  const yearCases = loaded.data?.yearCases ?? [];
  const chosen = caseId || yearCases[0]?.id || '';

  async function prepare() {
    if (await run(() => simulator.prepare(chosen))) {
      notify('העברת הבדיקה הוכנה.');
      await loaded.reload();
    }
  }

  return (
    <section className="card card--padded stack">
      <h3>העברה ללירם — כלי בדיקה</h3>
      <Notice kind="warn">אין חיבור ללירם. הכלי מדמה את ההעברה כדי לבדוק את התהליך: הכנה, אישור, הרצה ובדיקה חוזרת. המיפוי לשדות של לירם לא אומת.</Notice>
      <div className="field-grid">
        <SelectField label={`תיק לשנת ${CURRENT_TAX_YEAR}`} value={chosen} onChange={e => setCaseId(e.target.value)}>
          {yearCases.map((item: CaseData) => <option key={item.id} value={item.id}>{shortName(item.name)} · אושרו {item.approved} מתוך {item.total}</option>)}
        </SelectField>
        <div className="field field--bottom"><Button variant="secondary" onClick={prepare} busy={busy} disabled={!chosen}>הכנת העברה לבדיקה</Button></div>
      </div>
      <p className="muted small">אפשר להכין העברה רק לתיק שכל המסמכים בו נבדקו ואושרו.</p>
      {error && <Notice kind="error">{error}</Notice>}
      {(loaded.data?.packets ?? []).map(packet => (
        <PacketRow key={packet.id} packet={packet} name={shortName(yearCases.find(c => c.id === packet.case_id)?.name ?? '')} onChanged={loaded.reload} />
      ))}
    </section>
  );
}

function PacketRow({ packet, name, onChanged }: { packet: Packet; name: string; onChanged: () => Promise<void> }) {
  const status = PACKET_STATUS[packet.status] ?? { tone: 'neutral' as Tone, label: 'מצב לא מוכר' };
  const notify = useToast();
  const [busy, setBusy] = useState(false);

  async function act(action: 'approve' | 'execute', loseResponse = false) {
    setBusy(true);
    try {
      await simulator.act(packet.id, action, loseResponse);
      await onChanged();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    } finally {
      setBusy(false);
    }
  }

  function download() {
    const blob = new Blob([JSON.stringify(packet, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);
    link.href = url;
    link.download = `tik-test-transfer-${newId().slice(0, 8)}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="packet">
      <div className="row-between">
        <b>{name || 'תיק'} · {packet.payload.year}</b>
        <Status tone={status.tone} label={status.label} />
      </div>
      <p className="muted small">{packet.payload.fields.length} ערכים</p>
      <div className="row">
        {packet.status === 'prepared' && <Button variant="secondary" busy={busy} onClick={() => act('approve')}>אישור ההעברה</Button>}
        {(packet.status === 'approved' || packet.status === 'unknown_outcome') && (
          <Button variant="secondary" busy={busy} onClick={() => act('execute')}>{packet.status === 'unknown_outcome' ? 'בדיקה חוזרת' : 'הרצה בכלי הבדיקה'}</Button>
        )}
        {packet.status === 'approved' && <Button variant="quiet" disabled={busy} onClick={() => act('execute', true)}>בדיקת ניתוק באמצע</Button>}
        <Button variant="quiet" onClick={download}>הורדת הקובץ</Button>
      </div>
    </div>
  );
}
