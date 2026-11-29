import { useState, type ChangeEvent } from 'react';
import { operations } from '../../api';
import { Button } from '../../components/Button';
import { SelectField } from '../../components/Field';
import { Icon } from '../../components/Icon';
import { Notice } from '../../components/Notice';
import { useToast } from '../../components/Toast';
import { shortName } from '../../lib/copy';
import { CURRENT_TAX_YEAR, yearChoices } from '../../lib/format';
import { useAction } from '../../lib/hooks';
import type { ImportBatch, ImportRow } from '../../types';

function RowList({ title, rows, note }: { title: string; rows: ImportRow[]; note?: string }) {
  return (
    <section className="card">
      <header className="card__header"><h3>{title}</h3><span className="muted">{rows.length}</span></header>
      <div className="card__body">
        {note && <p className="muted small">{note}</p>}
        {rows.length ? (
          <ul className="import-rows">
            {rows.slice(0, 50).map(row => <li key={row.identifier}><b>{shortName(row.name)}</b> <span className="muted ltr">{row.identifier}</span></li>)}
            {rows.length > 50 && <li className="muted">ועוד {rows.length - 50}</li>}
          </ul>
        ) : <p className="muted">אין.</p>}
      </div>
    </section>
  );
}

export function ImportClients() {
  const [year, setYear] = useState(CURRENT_TAX_YEAR);
  const [batch, setBatch] = useState<ImportBatch | null>(null);
  const { busy, error, run } = useAction();
  const notify = useToast();

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setBatch(await run(() => operations.importPreview(file, year)));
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
      {batch && (
        <>
          <RowList title="לקוחות חדשים" rows={batch.diff.added} />
          <RowList title="שם השתנה" rows={batch.diff.changed} />
          <RowList title="לא מופיעים בקובץ" rows={batch.diff.absent} note="הם יישארו במערכת כמו שהם." />
          <p className="muted">{batch.diff.unchanged} לקוחות בלי שינוי.</p>
          <div className="row">
            <Button large onClick={apply} busy={busy} disabled={batch.status === 'applied'} icon="check">
              {batch.status === 'applied' ? 'הרשימה עודכנה' : 'אישור ועדכון הרשימה'}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
