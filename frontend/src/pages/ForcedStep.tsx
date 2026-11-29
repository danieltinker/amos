import { Brand } from '../components/Brand';
import { Button } from '../components/Button';
import { Notice } from '../components/Notice';
import type { ForcedStep as Step } from '../types';
import { Authenticator, ChangePassword } from './settings/Account';

/** The one screen a confined staff session may use: a new password, or an authenticator app. */
export function ForcedStep({ step, onDone, onSignOut }: { step: Step; onDone: () => void; onSignOut: () => void }) {
  const password = step === 'password_change_required';
  return (
    <main className="signin">
      <div className="signin__card signin__card--wide">
        <Brand subtitle="לקוחות ומסמכים של המשרד" />
        <div>
          <h1 className="signin__title">{password ? 'בחירת סיסמה חדשה' : 'הגדרת אפליקציית אימות'}</h1>
          <p className="muted">
            {password
              ? 'לפני שממשיכים, מחליפים את הסיסמה הזמנית בסיסמה אישית.'
              : 'במשרד הוחלט שכל כניסה תהיה עם קוד מהטלפון. מגדירים פעם אחת, ואז ממשיכים לעבוד.'}
          </p>
        </div>
        {password ? <ChangePassword onDone={onDone} /> : <Authenticator enabled={false} onEnabled={onDone} />}
        <Notice kind="info">אחרי השלב הזה תגיעו ישר לדואר הנכנס.</Notice>
        <div><Button variant="quiet" icon="logout" onClick={onSignOut}>יציאה</Button></div>
      </div>
    </main>
  );
}
