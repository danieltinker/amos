// "דיווח על בעיה": the office's way to tell the developer something went wrong. Ten seconds:
// tap a quick choice or write a line (both optional), send, see "נשמר, תודה".
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { notes } from '../apiV03';
import { useAction } from '../lib/hooks';
import { Button } from './Button';
import { Dialog } from './Dialog';
import { TextAreaField } from './Field';
import { Icon } from './Icon';
import { Notice } from './Notice';

const QUICK_FOR_DOCUMENT = [
  'שויך ללקוח הלא נכון',
  'זוהה סוג מסמך לא נכון',
  'שנת המס לא נכונה',
  'שויך לבד ולא היה צריך',
  'המסמך לא נקרא',
];

const QUICK_GENERAL = ['משהו לא עבד', 'משהו לא ברור במסך', 'חסר מסמך שנשלח'];

const MAX = 2000;

interface Props {
  /** The document the report is about, when it is opened from a document panel. */
  documentId?: string;
  /** `button`: a small secondary button; `nav`: a quiet link-style button for the side bar. */
  look?: 'button' | 'nav';
}

export function ReportProblem({ documentId, look = 'button' }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {look === 'nav' ? (
        <button type="button" className="report-link" onClick={() => setOpen(true)}>
          <Icon name="flag" size={18} />
          <span>דיווח על בעיה</span>
        </button>
      ) : (
        <Button variant="quiet" icon="flag" className="report-btn" aria-label="דיווח על בעיה" title="דיווח על בעיה" onClick={() => setOpen(true)}>
          <span className="report-btn__text">דיווח על בעיה</span>
        </Button>
      )}
      {/* A portal, so the dialog is not styled as part of the document panel it opens from. */}
      {open && createPortal(<ReportDialog documentId={documentId} onClose={() => setOpen(false)} />, document.body)}
    </>
  );
}

function ReportDialog({ documentId, onClose }: { documentId?: string; onClose: () => void }) {
  const [text, setText] = useState('');
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  const quick = documentId ? QUICK_FOR_DOCUMENT : QUICK_GENERAL;
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!saved) return;
    const timer = window.setTimeout(() => closeRef.current(), 2500);
    return () => window.clearTimeout(timer);
  }, [saved]);

  function addQuick(phrase: string) {
    setText(current => {
      if (current.includes(phrase)) return current;
      const joined = current.trim() ? `${current.trim()}. ${phrase}` : phrase;
      return joined.slice(0, MAX);
    });
  }

  async function send() {
    const done = await run(() => notes.create(text, documentId ?? null));
    if (done) setSaved(true);
  }

  return (
    <Dialog
      title="דיווח על בעיה"
      onClose={onClose}
      footer={saved ? (
        <Button onClick={onClose}>סגירה</Button>
      ) : (
        <>
          <Button onClick={send} busy={busy} icon="check">שליחה</Button>
          <Button variant="quiet" onClick={onClose}>ביטול</Button>
        </>
      )}
    >
      {saved ? (
        <div className="report-saved" role="status">
          <span className="report-saved__icon"><Icon name="checkCircle" size={32} /></span>
          <b>נשמר, תודה.</b>
          <span className="muted">הדיווח הגיע למי שאחראי על המערכת.</span>
        </div>
      ) : (
        <div className="stack">
          <p className="muted">
            {documentId ? 'הדיווח נשמר יחד עם המסמך הזה. ' : ''}אפשר לבחור משפט מוכן, לכתוב בקצרה, או פשוט לשלוח.
          </p>
          <div className="chips report-chips" role="group" aria-label="משפטים מוכנים">
            {quick.map(phrase => (
              <button key={phrase} type="button" className="chip" aria-pressed={text.includes(phrase)} onClick={() => addQuick(phrase)}>
                {phrase}
              </button>
            ))}
          </div>
          <TextAreaField
            label="מה קרה? (לא חובה)"
            value={text}
            maxLength={MAX}
            onChange={event => setText(event.target.value)}
            placeholder="למשל: המסמך נכנס לשנה הלא נכונה"
            hint="לא צריך לכתוב פרטים מזהים. הדיווח נשאר בשרת של המשרד."
            data-autofocus
          />
          {error && <Notice kind="error">{error}</Notice>}
        </div>
      )}
    </Dialog>
  );
}
