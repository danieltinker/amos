import { useState, type ChangeEvent } from 'react';
import { ApiError, operations } from '../../api';
import { importer, type ImportPreview, type ImportWarning, type RejectedRow } from '../../apiV03';
import { Button } from '../../components/Button';
import { SelectField } from '../../components/Field';
import { Icon } from '../../components/Icon';
import { Notice } from '../../components/Notice';
import { useToast } from '../../components/Toast';
import { importRejectText, importWarningText } from '../../lib/codes';
import { shortName } from '../../lib/copy';
import { CURRENT_TAX_YEAR, yearChoices } from '../../lib/format';
import { useAction } from '../../lib/hooks';
import type { ImportRow } from '../../types';

function RowList({ title, rows, note }: { title: string; rows: ImportRow[]; note?: string }) {
  return (
    <section className="card">
      <header className="card__header"><h3>{title}</h3><span className="muted">{rows.length}</span></header>
      <div className="card__body">
        {note && <p className="muted small">{note}</p>}
        {rows.length ? (
          <ul className="import-rows">
            {rows.slice(0, 50).map(row => <li key={row.identifier}><b>{shortName(row.name)}</b> <span className="muted ltr">{row.identifier}</span>{row.staff_renamed && <span className="muted small"> · יחליף שם שהצוות שינה ידנית ({row.current_name})</span>}{row.partner_identifier && <span className="muted small"> · בן/בת זוג: {row.partner_name ? `${shortName(row.partner_name)} ` : ''}<span className="ltr">{row.partner_identifier}</span></span>}</li>)}
            {rows.length > 50 && <li className="muted">ועוד {rows.length - 50}</li>}
          </ul>
        ) : <p className="muted">אין.</p>}
      </div>
    </section>
  );
}

/** The rows that will not be imported, each with its reason in plain words. */
function RejectedList({ rows }: { rows: RejectedRow[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 20);
  return (
    <section className="card card--attention">
      <header className="card__header"><h3><Icon name="alert" />שורות שלא ייובאו</h3><span className="muted">{rows.length}</span></header>
      <div className="card__body stack">
        <p className="muted small">השורות האלה יידלגו. כל שאר השורות ייובאו כרגיל. אפשר לתקן אותן בקובץ ולהעלות אותו שוב.</p>
        <ul className="import-rejected">
          {shown.map(row => (
            <li key={row.row}>
              <b>שורה {row.row}</b>
              <span>{importRejectText(row.reasonCode)}</span>
            </li>
          ))}
        </ul>
        {rows.length > 20 && (
          <button type="button" className="link-btn small" onClick={() => setAll(v => !v)}>
            {all ? 'להציג פחות' : `להציג את כל ${rows.length} השורות`}
          </button>
        )}
      </div>
    </section>
  );
}

/** Rows that will be imported, but that someone should look at. */
function WarningList({ rows }: { rows: ImportWarning[] }) {
  return (
    <section className="card">
      <header className="card__header"><h3><Icon name="alert" />שורות שכדאי לבדוק</h3><span className="muted">{rows.length}</span></header>
      <div className="card__body stack">
        <p className="muted small">השורות האלה ייובאו, אבל משהו בהן נראה לא תקין.</p>
        <ul className="import-rejected">
          {rows.slice(0, 20).map(row => (
            <li key={row.row}>
              <b>שורה {row.row}</b>
              <span>{importWarningText(row.code)}</span>
            </li>
          ))}
          {rows.length > 20 && <li className="muted">ועוד {rows.length - 20}</li>}
        </ul>
      </div>
    </section>
  );
}

export function ImportClients() {
  const [year, setYear] = useState(CURRENT_TAX_YEAR);
  const [batch, setBatch] = useState<ImportPreview | null>(null);
  const [file, setFile] = useState<File | null>(null);
  // W7: two columns headed as an ID; the person says which one is the client's.
  const [idColumns, setIdColumns] = useState<{ column: string; header: string }[] | null>(null);
  const [idColumn, setIdColumn] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function preview(chosen: File, sheet?: string | null, column: string | null = idColumn) {
    setBatch(await run(async () => {
      try {
        return await importer.preview(chosen, year, sheet, column);
      } catch (problem) {
        if (problem instanceof ApiError && problem.code === 'two_id_columns' && Array.isArray(problem.extra.columns)) {
          setIdColumns(problem.extra.columns as { column: string; header: string }[]);
        }
        throw problem;
      }
    }));
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0];
    event.target.value = '';
    if (!chosen) return;
    setFile(chosen);
    setIdColumns(null);
    setIdColumn(null);
    await preview(chosen, null, null);
  }

  async function apply() {
    if (!batch) return;
    const done = await run(() => operations.importApply(batch.id));
    if (done) {
      setBatch({ ...batch, status: done.status });
      notify('רשימת הלקוחות עודכנה. לקוחות שלא הופיעו בקובץ נשארו במערכת.');
    }
  }

  return (
    <div className="stack">
      <div>
        <h2 className="section-title">ייבוא רשימת לקוחות</h2>
        <p className="muted">מעלים קובץ, רואים מה ישתנה, ורק אז מאשרים. אף לקוח לא נמחק בגלל שהוא לא מופיע בקובץ.</p>
      </div>
      <div className="card card--padded stack">
        <SelectField label="שנת מס לתיקים חדשים" value={year} onChange={e => setYear(Number(e.target.value))}>
          {yearChoices().map(y => <option key={y} value={y}>{y}</option>)}
        </SelectField>
        <label className="dropzone dropzone--small">
          <Icon name="upload" size={28} />
          <b>בחירת קובץ CSV או Excel</b>
          <span className="muted small">עמודות חובה: מספר תיק או ת.ז, ושם. אפשר גם טלפון ומייל.</span>
          <input type="file" accept=".csv,.xlsx" className="visually-hidden" onChange={choose} />
        </label>
      </div>
      {error && <Notice kind="error">{error}</Notice>}
      {file && idColumns && (
        <div className="card card--padded stack">
          <SelectField
            label="באיזו עמודה נמצאת תעודת הזהות של הלקוח?"
            value={idColumn ?? ''}
            disabled={busy}
            onChange={e => { setIdColumn(e.target.value); void preview(file, batch?.sheet, e.target.value); }}
          >
            {!idColumn && <option value="">בחרו עמודה</option>}
            {idColumns.map(c => <option key={c.column} value={c.column}>{`עמודה ${c.column} (${c.header})`}</option>)}
          </SelectField>
        </div>
      )}
      {batch && file && batch.sheets.length > 1 && (
        <div className="card card--padded stack">
          <SelectField
            label="מאיזה גיליון בקובץ לקחת את הלקוחות?"
            hint="בקובץ יש כמה גיליונות. בחרנו את זה שנראה מתאים; אפשר להחליף ולראות שוב מה ישתנה."
            value={batch.sheet ?? ''}
            disabled={busy || batch.status === 'applied'}
            onChange={e => void preview(file, e.target.value)}
          >
            {!batch.sheet && <option value="">בחרו גיליון</option>}
            {batch.sheets.map(name => <option key={name} value={name}>{name}</option>)}
          </SelectField>
        </div>
      )}
      {batch && (
        <>
          {batch.rejected.length > 0 && <RejectedList rows={batch.rejected} />}
          {batch.warnings.length > 0 && <WarningList rows={batch.warnings} />}
          {!!batch.diff.staff_renamed && (
            <Notice kind="warn">
              {batch.diff.staff_renamed === 1
                ? 'שם אחד שהצוות שינה ידנית יוחלף בשם מהקובץ.'
                : `${batch.diff.staff_renamed} שמות שהצוות שינה ידנית יוחלפו בשמות מהקובץ.`}{' '}
              אם השם במערכת הוא הנכון, תקנו אותו בקובץ לפני האישור.
            </Notice>
          )}
          <RowList title="לקוחות חדשים" rows={batch.diff.added} />
          <RowList title="שם השתנה" rows={batch.diff.changed} />
          <RowList title="לא מופיעים בקובץ" rows={batch.diff.absent} note="הם יישארו במערכת כמו שהם." />
          <p className="muted">{batch.diff.unchanged} לקוחות בלי שינוי.</p>
          <div className="row">
            <Button large onClick={apply} busy={busy} disabled={batch.status === 'applied'} icon="check">
              {batch.status === 'applied' ? 'הרשימה עודכנה' : batch.rejected.length ? 'אישור ועדכון, בלי השורות שלא ייובאו' : 'אישור ועדכון הרשימה'}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
