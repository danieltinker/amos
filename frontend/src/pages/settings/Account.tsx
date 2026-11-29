import { useState, type FormEvent } from 'react';
import { session } from '../../api';
import { Button } from '../../components/Button';
import { TextField } from '../../components/Field';
import { Notice } from '../../components/Notice';
import { QrCode } from '../../components/QrCode';
import { Status } from '../../components/Status';
import { useToast } from '../../components/Toast';
import { useApp } from '../../lib/app';
import { actorName, shortName } from '../../lib/copy';
import { useAction } from '../../lib/hooks';
import type { MfaSetup } from '../../types';

const MIN_PASSWORD = 12;

export function Account() {
  const { me, names } = useApp();
  const testSession = me.actor_id.startsWith('test-employee-');
  return (
    <div className="stack">
      <div>
        <h2 className="section-title">החשבון שלי</h2>
        <p className="muted">{shortName(me.display_name || actorName(me.actor_id, names))}</p>
      </div>
      {testSession ? (
        <Notice kind="info">נכנסתם כעובדת בדיקה. לחשבון בדיקה אין סיסמה ואין אפליקציית אימות.</Notice>
      ) : (
        <>
          {me.must_change_password && <Notice kind="warn">צריך לבחור סיסמה חדשה לפני שממשיכים לעבוד.</Notice>}
          <ChangePassword />
          <Authenticator enabled={Boolean(me.mfa_enabled)} />
        </>
      )}
    </div>
  );
}

export function ChangePassword({ onDone }: { onDone?: () => void }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const { busy, error, run } = useAction();
  const notify = useToast();
  const mismatch = again.length > 0 && again !== next;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await run(() => session.changePassword(current, next));
    if (done) {
      notify('הסיסמה הוחלפה.');
      setCurrent('');
      setNext('');
      setAgain('');
      onDone?.();
    }
  }

  return (
    <form className="card card--padded stack" onSubmit={submit}>
      <h3>החלפת סיסמה</h3>
      <TextField label="הסיסמה הנוכחית" type="password" dir="ltr" autoComplete="current-password" value={current} onChange={e => setCurrent(e.target.value)} required />
      <div className="field-grid">
        <TextField label="סיסמה חדשה" hint={`לפחות ${MIN_PASSWORD} תווים. משפט קצר שקל לזכור עובד טוב.`} type="password" dir="ltr" autoComplete="new-password" value={next} onChange={e => setNext(e.target.value)} required />
        <TextField label="שוב את הסיסמה החדשה" type="password" dir="ltr" autoComplete="new-password" value={again} onChange={e => setAgain(e.target.value)} error={mismatch ? 'הסיסמאות לא זהות.' : ''} required />
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      <div><Button type="submit" variant="secondary" busy={busy} disabled={!current || next.length < MIN_PASSWORD || next !== again}>החלפת הסיסמה</Button></div>
    </form>
  );
}

/** Groups a secret as `ABCD EFGH …` so it can be typed into an authenticator app by hand. */
function grouped(secret: string): string {
  return secret.replace(/(.{4})/g, '$1 ').trim();
}

export function Authenticator({ enabled, onEnabled }: { enabled: boolean; onEnabled?: () => void }) {
  const [active, setActive] = useState(enabled);
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [disabling, setDisabling] = useState(false);
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function start() {
    setSetup(await run(() => session.mfaSetup()));
  }

  async function enable(event: FormEvent) {
    event.preventDefault();
    if (await run(() => session.mfaEnable(code))) {
      notify('אפליקציית האימות הופעלה. מעכשיו תתבקשו לקוד בכל כניסה.');
      setActive(true);
      setSetup(null);
      setCode('');
      onEnabled?.();
    }
  }

  async function disable(event: FormEvent) {
    event.preventDefault();
    if (await run(() => session.mfaDisable(password, code))) {
      notify('אפליקציית האימות כובתה.');
      setActive(false);
      setDisabling(false);
      setCode('');
      setPassword('');
    }
  }

  return (
    <section className="card card--padded stack">
      <div className="row-between">
        <h3>אפליקציית אימות</h3>
        <Status tone={active ? 'approved' : 'neutral'} label={active ? 'פעילה' : 'לא פעילה'} />
      </div>
      <p className="muted">קוד מתחלף מהטלפון, בנוסף לסיסמה. מתאים ל-Google Authenticator, Microsoft Authenticator ודומות.</p>
      {!active && !setup && <div><Button variant="secondary" onClick={start} busy={busy}>הפעלה</Button></div>}
      {setup && (
        <form className="stack" onSubmit={enable}>
          <p>סורקים את הקוד עם אפליקציית האימות בטלפון:</p>
          <QrCode value={setup.otpauth_uri} label="קוד להוספת החשבון לאפליקציית האימות" />
          <details className="disclosure">
            <summary>אי אפשר לסרוק? הקלדת מפתח</summary>
            <p className="secret ltr">{grouped(setup.secret)}</p>
          </details>
          <TextField label="הקוד שהאפליקציה מציגה" inputMode="numeric" dir="ltr" autoComplete="one-time-code" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} autoFocus />
          <div className="row">
            <Button type="submit" variant="secondary" busy={busy} disabled={code.length !== 6}>אישור</Button>
            <Button variant="quiet" onClick={() => setSetup(null)}>ביטול</Button>
          </div>
        </form>
      )}
      {active && !disabling && !onEnabled && <div><Button variant="quiet" onClick={() => setDisabling(true)}>כיבוי</Button></div>}
      {active && disabling && (
        <form className="stack" onSubmit={disable}>
          <div className="field-grid">
            <TextField label="הסיסמה שלך" type="password" dir="ltr" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} />
            <TextField label="קוד מהאפליקציה" inputMode="numeric" dir="ltr" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} />
          </div>
          <div className="row">
            <Button type="submit" variant="danger" busy={busy} disabled={!password || code.length !== 6}>כיבוי אפליקציית האימות</Button>
            <Button variant="quiet" onClick={() => setDisabling(false)}>ביטול</Button>
          </div>
        </form>
      )}
      {error && <Notice kind="error">{error}</Notice>}
    </section>
  );
}
