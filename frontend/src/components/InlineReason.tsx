import { useState, type FormEvent } from 'react';
import { Button } from './Button';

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
  const valid = reason.trim().length >= 2;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (valid) void onConfirm(reason.trim());
  }

  return (
    <form className="inline-reason" onSubmit={submit}>
      <label className="field">
        <span className="field__label">{label}</span>
        <input className="input" value={reason} onChange={event => setReason(event.target.value)} placeholder={placeholder} data-autofocus autoFocus maxLength={500} />
      </label>
      {quickReasons.length > 0 && (
        <div className="quick-reasons" role="group" aria-label="סיבות נפוצות">
          {quickReasons.map(text => (
            <button key={text} type="button" className="chip" aria-pressed={reason === text} onClick={() => setReason(text)}>{text}</button>
          ))}
        </div>
      )}
      <div className="row">
        <Button type="submit" variant="secondary" disabled={!valid} busy={busy}>{confirmLabel}</Button>
        <Button variant="quiet" onClick={onCancel}>ביטול</Button>
      </div>
    </form>
  );
}
