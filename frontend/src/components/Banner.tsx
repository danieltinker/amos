import type { Environment } from '../types';
import { Icon } from './Icon';

/** The environment strip. Test: synthetic data only. Staging: a slim "trial" line. */
export function Banner({ environment, mock }: { environment: Environment; mock: boolean }) {
  if (mock) {
    return (
      <div className="env-banner env-banner--mock">
        <Icon name="test" size={16} />
        תצוגה עם נתוני דוגמה בלבד — אין שרת מאחורי המסך הזה
      </div>
    );
  }
  if (environment === 'staging') return <div className="env-banner env-banner--slim">סביבת ניסיון</div>;
  if (environment !== 'test') return null;
  return (
    <div className="env-banner">
      <Icon name="shield" size={16} />
      סביבת בדיקה · נתונים לדוגמה בלבד · אין חיבור למערכות המשרד
    </div>
  );
}
