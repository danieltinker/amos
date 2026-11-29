import { useState, type FormEvent } from 'react';
import { staffUsers } from '../../api';
import { Button } from '../../components/Button';
import { EmptyState } from '../../components/EmptyState';
import { Checkbox, TextField } from '../../components/Field';
import { Notice } from '../../components/Notice';
import { Status } from '../../components/Status';
import { useToast } from '../../components/Toast';
import { formatWhen } from '../../lib/format';
import { messageOf, useAction, useLoad } from '../../lib/hooks';
import type { StaffRole, StaffUser } from '../../types';

const ROLE_LABEL: Record<StaffRole, string> = { admin: 'ניהול', staff: 'צוות' };
const MIN_PASSWORD = 12;

export function Users() {
  const users = useLoad(() => staffUsers.list(), []);
  const [adding, setAdding] = useState(false);

  return (
    <div className="stack">
      <div className="row-between">
        <div>
          <h2 className="section-title">משתמשי המשרד</h2>
          <p className="muted">מי יכול להיכנס למערכת. רק מנהלים רואים את המסך הזה.</p>
        </div>
        {!adding && <Button icon="userPlus" onClick={() => setAdding(true)}>משתמש חדש</Button>}
      </div>
      {users.error && <Notice kind="error">{users.error}</Notice>}
      {adding && <AddUser onDone={async added => { setAdding(false); if (added) await users.reload(); }} />}
      {users.data && !users.data.length && !adding && (
        <EmptyState icon="users" title="עוד אין משתמשים במשרד">בסביבת הבדיקה נכנסים כעובדות בדיקה. משתמש אמיתי נפתח עם "משתמש חדש".</EmptyState>
      )}
      {users.data && users.data.length > 0 && (
        <div className="card">
          <ul className="user-list">
            {users.data.map(user => <UserRow key={user.id} user={user} onChanged={users.reload} />)}
          </ul>
        </div>
      )}
    </div>
  );
}

function UserRow({ user, onChanged }: { user: StaffUser; onChanged: () => Promise<void> }) {
  const [resetting, setResetting] = useState(false);
  const [password, setPassword] = useState('');
  const notify = useToast();
  const { busy, error, run } = useAction();

  async function change(patch: Parameters<typeof staffUsers.update>[1], message: string) {
    try {
      await staffUsers.update(user.id, patch);
      notify(message);
      await onChanged();
    } catch (problem) {
      notify(messageOf(problem), { error: true });
    }
  }

  async function reset(event: FormEvent) {
    event.preventDefault();
    const done = await run(() => staffUsers.update(user.id, { new_password: password }));
    if (done) {
      notify(`נקבעה סיסמה זמנית ל${user.display_name}. בכניסה הבאה תתבקש החלפה שלה.`);
      setResetting(false);
      setPassword('');
    }
  }

  return (
    <li className="user-row">
      <div className="user-row__main">
        <span className="avatar" aria-hidden="true">{user.display_name.slice(0, 1)}</span>
        <span className="grow">
          <b>{user.display_name}</b>
          <span className="muted small"><bdi dir="ltr">{user.username}</bdi> · {ROLE_LABEL[user.role]}{user.mfa_enabled ? ' · עם אפליקציית אימות' : ''}</span>
          <span className="muted small">{user.last_login_at ? `כניסה אחרונה: ${formatWhen(user.last_login_at)}` : 'עוד לא הייתה כניסה'}</span>
        </span>
        <Status tone={user.active ? 'approved' : 'neutral'} label={user.active ? 'פעיל' : 'מושבת'} />
      </div>
      <div className="row user-row__actions">
        <Button variant="quiet" onClick={() => change({ role: user.role === 'admin' ? 'staff' : 'admin' }, 'ההרשאה עודכנה.')}>
          {user.role === 'admin' ? 'הסרת הרשאת ניהול' : 'מתן הרשאת ניהול'}
        </Button>
        <Button variant="quiet" onClick={() => setResetting(value => !value)}>סיסמה זמנית</Button>
        {user.mfa_enabled && (
          <Button variant="quiet" onClick={() => change({ reset_mfa: true }, 'אפליקציית האימות אופסה. בכניסה הבאה אפשר להגדיר אותה מחדש.')}>איפוס אפליקציית אימות</Button>
        )}
        <Button variant={user.active ? 'danger' : 'secondary'} onClick={() => change({ active: !user.active }, user.active ? 'המשתמש הושבת. הוא לא יוכל להיכנס.' : 'המשתמש הופעל.')}>
          {user.active ? 'השבתה' : 'הפעלה'}
        </Button>
      </div>
      {resetting && (
        <form className="inline-reason" onSubmit={reset}>
          <TextField label="סיסמה זמנית" hint={`לפחות ${MIN_PASSWORD} תווים. מוסרים אותה למשתמש בעל פה.`} type="text" dir="ltr" value={password} onChange={e => setPassword(e.target.value)} autoComplete="new-password" autoFocus />
          {error && <Notice kind="error">{error}</Notice>}
          <div className="row">
            <Button type="submit" variant="secondary" busy={busy} disabled={password.length < MIN_PASSWORD}>קביעת הסיסמה</Button>
            <Button variant="quiet" onClick={() => setResetting(false)}>ביטול</Button>
          </div>
        </form>
      )}
    </li>
  );
}

function AddUser({ onDone }: { onDone: (added: boolean) => Promise<void> }) {
  const [form, setForm] = useState({ username: '', display_name: '', role: 'staff' as StaffRole, password: '' });
  const [admin, setAdmin] = useState(false);
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const created = await run(() => staffUsers.create({ ...form, username: form.username.trim().toLowerCase(), role: admin ? 'admin' : 'staff' }));
    if (created) {
      notify(`המשתמש של ${created.display_name} נפתח. בכניסה הראשונה תתבקש בחירת סיסמה חדשה.`);
      await onDone(true);
    }
  }

  return (
    <form className="card card--padded stack" onSubmit={submit}>
      <h3>משתמש חדש</h3>
      <div className="field-grid">
        <TextField label="שם להצגה" value={form.display_name} onChange={e => setForm({ ...form, display_name: e.target.value })} required autoFocus />
        <TextField label="שם משתמש" hint="אותיות באנגלית, בלי רווחים" dir="ltr" value={form.username} onChange={e => setForm({ ...form, username: e.target.value })} autoComplete="off" required />
      </div>
      <TextField label="סיסמה זמנית" hint={`לפחות ${MIN_PASSWORD} תווים`} dir="ltr" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} autoComplete="new-password" required />
      <Checkbox label="הרשאת ניהול: אפשר לנהל את משתמשי המשרד" checked={admin} onChange={e => setAdmin(e.target.checked)} />
      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button type="submit" busy={busy} disabled={!form.username.trim() || !form.display_name.trim() || form.password.length < MIN_PASSWORD}>הוספת המשתמש</Button>
        <Button variant="quiet" onClick={() => void onDone(false)}>ביטול</Button>
      </div>
    </form>
  );
}
