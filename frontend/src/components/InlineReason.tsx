import { useState, type FormEvent } from 'react';
import { Button } from './Button';

/** The server refuses shorter reasons; a few words say more than a letter or two. */
export const MIN_REASON = 5;

interface InlineReasonProps {
  label: string;
  confirmLabel: string;
  onConfirm: (reason: string) => Promise<unknown> | void;
  onCancel: () => void;
  busy?: boolean;
  quickReasons?: string[];
  placeholder?: string;
}

/** A short reason typed in place, instead of a browser prompt(). */
export function InlineReason({ label, confirmLabel, onConfirm, onCancel, busy, quickReasons = [], placeholder }: InlineReasonProps) {
  const [reason, setReason] = useState('');
  const [tried, setTried] = useState(false);
  const valid = reason.trim().length >= MIN_REASON;

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (valid) void onConfirm(reason.trim());
  }

  return (
    <form className="inline-reason" onSubmit={submit}>
      <label className="field">
        <span className="field__label">{label}</span>
        <input className="input" value={reason} onChange={event => setReason(event.target.value)} placeholder={placeholder} data-autofocus autoFocus maxLength={500} aria-invalid={tried && !valid ? true : undefined} />
        {tried && !valid && <span className="field__error">צריך לכתוב לפחות {MIN_REASON} תווים — משפט קצר שמסביר.</span>}
      </label>
      {quickReasons.length > 0 && (
        <div className="quick-reasons" role="group" aria-label="סיבות נפוצות">
          {quickReasons.map(text => (
            <button key={text} type="button" className="chip" aria-pressed={reason === text} onClick={() => setReason(text)}>{text}</button>
          ))}
        </div>
      )}
      <div className="row">
        <Button type="submit" variant="secondary" disabled={!reason.trim()} busy={busy}>{confirmLabel}</Button>
        <Button variant="quiet" onClick={onCancel}>ביטול</Button>
      </div>
    </form>
  );
}
