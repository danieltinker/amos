import { useState, type FormEvent } from 'react';
import { ApiError, session, setCsrf, setErrorAudience } from '../api';
import { Brand } from '../components/Brand';
import { Button } from '../components/Button';
import { TextField } from '../components/Field';
import { Icon } from '../components/Icon';
import { Notice } from '../components/Notice';
import { Tabs, tabPanelProps } from '../components/Tabs';
import { messageOf, useAction } from '../lib/hooks';
import type { AppConfig, CodeRequestResponse } from '../types';

type Mode = 'staff' | 'client';

function initialMode(config: AppConfig): Mode {
  if (!config.portal_enabled) return 'staff';
  if (window.location.hash.startsWith('#/portal')) return 'client';
  return window.matchMedia('(max-width: 640px)').matches ? 'client' : 'staff';
}

export function SignIn({ config, onSignedIn }: { config: AppConfig; onSignedIn: () => Promise<void> }) {
  const [mode, setMode] = useState<Mode>(() => initialMode(config));
  setErrorAudience(mode === 'staff' ? 'staff' : 'client');
  const showTabs = config.portal_enabled;
  return (
    <main className="signin">
      <div className="signin__card">
        <Brand subtitle="לקוחות ומסמכים של המשרד" />
        {showTabs && (
          <Tabs
            idPrefix="signin"
            label="סוג הכניסה"
            value={mode}
            onChange={setMode}
            items={[
              { id: 'staff', label: 'צוות המשרד' },
              { id: 'client', label: 'לקוחות המשרד' },
            ]}
          />
        )}
        <div {...(showTabs ? tabPanelProps('signin', mode) : {})} className="signin__panel">
          {mode === 'staff' ? <StaffSignIn config={config} onSignedIn={onSignedIn} /> : <ClientSignIn config={config} onSignedIn={onSignedIn} />}
        </div>
      </div>
    </main>
  );
}

function StaffSignIn({ config, onSignedIn }: { config: AppConfig; onSignedIn: () => Promise<void> }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [needCode, setNeedCode] = useState(false);
  const { busy, error, setError, run } = useAction();
  const testLogin = config.test_login;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError('');
    try {
      const result = await session.staffLogin(username.trim(), password, needCode ? code.trim() : undefined);
      setCsrf(result.csrf);
      await onSignedIn();
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'mfa_required') {
        setNeedCode(true);
        return;
      }
      if (problem instanceof ApiError && problem.code === 'locked') {
        setError('החשבון ננעל לרבע שעה אחרי כמה ניסיונות שגויים. נסו שוב מאוחר יותר.');
        return;
      }
      if (problem instanceof ApiError && problem.code === 'invalid') {
        setError(needCode ? 'הקוד לא נכון, או ששם המשתמש והסיסמה לא נכונים. נסו שוב.' : 'שם המשתמש או הסיסמה לא נכונים.');
        return;
      }
      if (problem instanceof ApiError && problem.code === 'throttled') {
        setError('היו יותר מדי ניסיונות כניסה מהמחשב הזה. נסו שוב בעוד רבע שעה.');
        return;
      }
      setError(messageOf(problem));
    }
  }

  async function asTestEmployee(employee: number) {
    await run(async () => {
      const result = await session.testLogin(employee);
      setCsrf(result.csrf);
      await onSignedIn();
    });
  }

  return (
    <div className="stack">
      <div>
        <h1 className="signin__title">כניסה לצוות המשרד</h1>
        <p className="muted">עם שם המשתמש והסיסמה שקיבלתם מהמשרד.</p>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      <form className="stack" onSubmit={submit}>
        <TextField label="שם משתמש" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" dir="ltr" required disabled={needCode} />
        <TextField label="סיסמה" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" dir="ltr" required disabled={needCode} />
        {needCode && (
          <TextField
            label="קוד מאפליקציית האימות"
            hint="6 ספרות מהאפליקציה בטלפון שלכם"
            value={code}
            onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            inputMode="numeric"
            autoComplete="one-time-code"
            dir="ltr"
            autoFocus
            required
          />
        )}
        <Button type="submit" full large busy={busy}>{needCode ? 'אישור וכניסה' : 'כניסה'}</Button>
      </form>
      {testLogin && (
        <details className="disclosure signin__test">
          <summary><Icon name="chevron" size={16} />כניסת בדיקה</summary>
          <p className="muted small">רק בסביבת הבדיקה: כניסה בלי סיסמה כאחת מארבע עובדות לדוגמה.</p>
          <div className="signin__test-grid">
            {[1, 2, 3, 4].map(n => (
              <Button key={n} variant="secondary" onClick={() => asTestEmployee(n)} disabled={busy}>עובדת בדיקה {n}</Button>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

function ClientSignIn({ config, onSignedIn }: { config: AppConfig; onSignedIn: () => Promise<void> }) {
  const [phone, setPhone] = useState('');
  const [challenge, setChallenge] = useState<CodeRequestResponse | null>(null);
  const [code, setCode] = useState('');
  const { busy, error, setError, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!challenge) {
      await run(async () => setChallenge(await session.requestCode(phone)));
      return;
    }
    await run(async () => {
      try {
        const result = await session.verifyCode(challenge.challenge_id, code);
        setCsrf(result.csrf);
        await onSignedIn();
      } catch (problem) {
        if (problem instanceof ApiError && problem.status === 401) {
          setError('הקוד לא נכון או שפג תוקפו. אפשר לבקש קוד חדש.');
          return;
        }
        throw problem;
      }
    });
  }

  return (
    <div className="stack">
      <div>
        <h1 className="signin__title">המסמכים שלי</h1>
        <p className="muted">{challenge ? 'שלחנו קוד כניסה. הקוד תקף לחמש דקות.' : 'נשלח לכם קוד כניסה למספר שרשום במשרד.'}</p>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      <form className="stack" onSubmit={submit}>
        {!challenge ? (
          <TextField label="מספר הטלפון שלכם" type="tel" inputMode="tel" autoComplete="tel" value={phone} onChange={e => setPhone(e.target.value)} dir="ltr" required />
        ) : (
          <TextField
            label="קוד הכניסה"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            dir="ltr"
            autoFocus
            required
          />
        )}
        {challenge?.test_outbox_code && (
          <div className="test-outbox">
            <span>
              <b>תיבת הודעות לבדיקה</b>
              <span className="muted small">בסביבת הבדיקה הקוד מוצג כאן ולא נשלח בהודעה.</span>
            </span>
            <span className="ltr test-outbox__code">{challenge.test_outbox_code}</span>
            <Button variant="quiet" onClick={() => setCode(challenge.test_outbox_code ?? '')}>מילוי הקוד</Button>
          </div>
        )}
        <Button type="submit" full large busy={busy}>{challenge ? 'כניסה' : 'שליחת קוד'}</Button>
        {challenge && <Button variant="quiet" onClick={() => { setChallenge(null); setCode(''); }}>מספר אחר או קוד חדש</Button>}
      </form>
      {config.environment === 'test' && !challenge && (
        <p className="muted small">לבדיקה: 0500000001 (מאיה), 0500000002 (נועם), 0500000003 (דנה).</p>
      )}
    </div>
  );
}
