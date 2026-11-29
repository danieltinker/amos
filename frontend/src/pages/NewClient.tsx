import { useState, type FormEvent } from 'react';
import { clients } from '../api';
import { Button } from '../components/Button';
import { Checkbox, SelectField, TextField } from '../components/Field';
import { Notice } from '../components/Notice';
import { useToast } from '../components/Toast';
import { groupedCatalog, useApp } from '../lib/app';
import { ENTITY_TYPES, SECTORS, shortName } from '../lib/copy';
import { CURRENT_TAX_YEAR, yearChoices } from '../lib/format';
import { useAction } from '../lib/hooks';
import { hrefOf, navigate } from '../lib/router';
import type { CaseData, EntityType, NewClientRequest, Sector } from '../types';

const COMMON_KINDS = ['106', 'provident'];

interface NewClientFormProps {
  compact?: boolean;
  initialIdentifier?: string;
  initialYear?: number;
  initialKinds?: string[];
  onCreated: (created: CaseData) => void;
  onCancel?: () => void;
}

/** Pads a 5–8 digit ID with leading zeros; returns '' when it cannot be a 9-digit number. */
export function normalizeIdentifier(raw: string): string {
  const digits = raw.replace(/\D/g, '');
  if (digits.length < 5 || digits.length > 9) return '';
  return digits.padStart(9, '0');
}

export function NewClientForm({ compact, initialIdentifier = '', initialYear, initialKinds, onCreated, onCancel }: NewClientFormProps) {
  const { catalog } = useApp();
  const [form, setForm] = useState<NewClientRequest>({
    name: '',
    identifier: initialIdentifier,
    entity_type: 'person',
    sector: 'services',
    occupation: '',
    phone: '',
    email: '',
    license: '',
    year: initialYear ?? CURRENT_TAX_YEAR,
    requirements: [...new Set([...COMMON_KINDS, ...(initialKinds ?? [])])],
    enroll_contact: false,
  });
  const [tried, setTried] = useState(false);
  const { busy, error, run } = useAction();
  const known = new Set(catalog.map(entry => entry.id));

  function set<K extends keyof NewClientRequest>(key: K, value: NewClientRequest[K]) {
    setForm(current => ({ ...current, [key]: value }));
  }

  function toggleKind(kind: string, on: boolean) {
    set('requirements', on ? [...form.requirements, kind] : form.requirements.filter(item => item !== kind));
  }

  const identifier = normalizeIdentifier(form.identifier);
  const nameError = tried && form.name.trim().length < 2 ? 'צריך שם מלא, או שם העסק.' : '';
  const idError = tried && !identifier ? 'ת״ז או ח״פ הם 9 ספרות.' : '';
  const canEnroll = Boolean(form.phone.trim() || form.email.trim());

  async function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (form.name.trim().length < 2 || !identifier) return;
    const created = await run(() =>
      clients.create({
        ...form,
        name: form.name.trim(),
        identifier,
        requirements: form.requirements.filter(kind => known.has(kind)),
        enroll_contact: canEnroll && form.enroll_contact,
      }),
    );
    if (created) onCreated(created);
  }

  return (
    <form className={'stack new-client' + (compact ? ' new-client--compact' : '')} onSubmit={submit} noValidate>
      <fieldset className="stack">
        <legend>מי הלקוח</legend>
        <TextField label="שם מלא או שם העסק" value={form.name} onChange={e => set('name', e.target.value)} error={nameError} autoFocus={!compact} required />
        <div className="field-grid">
          <TextField
            label="ת״ז או ח״פ"
            value={form.identifier}
            onChange={e => set('identifier', e.target.value.replace(/\D/g, '').slice(0, 9))}
            inputMode="numeric"
            dir="ltr"
            error={idError}
            hint={!idError && form.identifier && identifier !== form.identifier ? `יישמר כ־${identifier}` : undefined}
            required
          />
          <SelectField label="סוג" value={form.entity_type} onChange={e => set('entity_type', e.target.value as EntityType)}>
            {ENTITY_TYPES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </SelectField>
        </div>
        <div className="field-grid">
          <TextField label="עיסוק" value={form.occupation} onChange={e => set('occupation', e.target.value)} />
          <SelectField label="סוג הפעילות" value={form.sector} onChange={e => set('sector', e.target.value as Sector)}>
            {SECTORS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </SelectField>
        </div>
      </fieldset>

      <fieldset className="stack">
        <legend>איך יוצרים קשר</legend>
        <div className="field-grid">
          <TextField label="טלפון נייד" type="tel" inputMode="tel" value={form.phone} onChange={e => set('phone', e.target.value)} dir="ltr" autoComplete="off" />
          <TextField label="מייל" type="email" value={form.email} onChange={e => set('email', e.target.value)} dir="ltr" autoComplete="off" />
        </div>
        <Checkbox
          boxed
          label={<>לאפשר ללקוח לשלוח מסמכים מהטלפון או המייל הזה<span className="field__hint check__hint">הלקוח יוכל גם להיכנס לפורטל ולראות מה חסר.</span></>}
          checked={canEnroll && Boolean(form.enroll_contact)}
          disabled={!canEnroll}
          onChange={e => set('enroll_contact', e.target.checked)}
        />
      </fieldset>

      <fieldset className="stack">
        <legend>מה צריך לקבל</legend>
        <SelectField label="שנת מס" value={form.year} onChange={e => set('year', Number(e.target.value))}>
          {yearChoices().map(y => <option key={y} value={y}>{y}</option>)}
        </SelectField>
        <div className="kind-groups">
          {groupedCatalog(catalog).map(([group, entries]) => (
            <div key={group} className="kind-group">
              {group && <h4>{group}</h4>}
              {entries.map(entry => (
                <Checkbox key={entry.id} label={entry.label} checked={form.requirements.includes(entry.id)} onChange={e => toggleKind(entry.id, e.target.checked)} />
              ))}
            </div>
          ))}
        </div>
      </fieldset>

      {error && <Notice kind="error">{error}</Notice>}
      <div className="row">
        <Button type="submit" large busy={busy} icon="userPlus">פתיחת הלקוח</Button>
        {onCancel && <Button variant="quiet" onClick={onCancel}>ביטול</Button>}
      </div>
    </form>
  );
}

export function NewClient() {
  const notify = useToast();
  return (
    <div className="page page--narrow">
      <a className="link-btn back-link" href={hrefOf({ name: 'clients' })}>חזרה ללקוחות</a>
      <header className="page-header">
        <div>
          <h1>לקוח חדש</h1>
          <p className="muted">פותחים את הלקוח ואת התיק לשנת המס, עם רשימת המסמכים שצריך לקבל.</p>
        </div>
      </header>
      <div className="card card--padded">
        <NewClientForm
          onCancel={() => navigate({ name: 'clients' })}
          onCreated={created => {
            notify(`הלקוח ${shortName(created.name)} נפתח, עם תיק לשנת ${created.year}.`);
            navigate({ name: 'client', id: created.client_id, year: created.year });
          }}
        />
      </div>
    </div>
  );
}
