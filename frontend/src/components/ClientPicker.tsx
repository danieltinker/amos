import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { clients } from '../api';
import { shortName } from '../lib/copy';
import { useDebounced } from '../lib/hooks';
import type { ClientRef } from '../types';
import { IconButton } from './Button';
import { Icon } from './Icon';

interface ClientPickerProps {
  label: string;
  value: ClientRef | null;
  onChange: (client: ClientRef | null) => void;
  hint?: string;
  autoFocus?: boolean;
}

/** Type-ahead on name, ת״ז, phone or email. An ARIA combobox with a listbox popup. */
export function ClientPicker({ label, value, onChange, hint, autoFocus }: ClientPickerProps) {
  const id = useId();
  const [text, setText] = useState('');
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState<ClientRef[]>([]);
  const [active, setActive] = useState(0);
  const [searching, setSearching] = useState(false);
  const query = useDebounced(text.trim(), 200);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!query) {
      setOptions([]);
      return;
    }
    let cancelled = false;
    setSearching(true);
    clients
      .list({ q: query, limit: 8 })
      .then(result => {
        if (cancelled) return;
        setOptions(result.items.map(item => ({ id: item.id, name: item.name, identifier: item.identifier })));
        setActive(0);
      })
      .catch(() => !cancelled && setOptions([]))
      .finally(() => !cancelled && setSearching(false));
    return () => {
      cancelled = true;
    };
  }, [query]);

  function choose(client: ClientRef) {
    onChange(client);
    setText('');
    setOpen(false);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setOpen(true);
      setActive(index => Math.min(index + 1, options.length - 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive(index => Math.max(index - 1, 0));
    } else if (event.key === 'Enter' && open && options[active]) {
      event.preventDefault();
      choose(options[active]);
    } else if (event.key === 'Escape' && open && query.length > 0) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    }
  }

  if (value) {
    return (
      <div className="field">
        <span className="field__label" id={id + '-label'}>{label}</span>
        <div className="picked" aria-labelledby={id + '-label'}>
          <span className="avatar" aria-hidden="true">{shortName(value.name).slice(0, 1)}</span>
          <span className="grow"><b>{shortName(value.name)}</b> <span className="muted ltr">{value.identifier}</span></span>
          <IconButton icon="close" label={'הסרת ' + shortName(value.name)} onClick={() => { onChange(null); window.setTimeout(() => inputRef.current?.focus(), 0); }} />
        </div>
      </div>
    );
  }

  const listId = id + '-list';
  const showList = open && query.length > 0;
  return (
    <div className="field combobox">
      <label className="field__label" htmlFor={id}>{label}</label>
      <div className="combobox__input-wrap">
        <Icon name="search" />
        <input
          ref={inputRef}
          id={id}
          className="input"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && options[active] ? `${listId}-${active}` : undefined}
          autoComplete="off"
          placeholder="שם, ת״ז או טלפון"
          value={text}
          autoFocus={autoFocus}
          onChange={event => { setText(event.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onBlur={() => window.setTimeout(() => setOpen(false), 150)}
          onKeyDown={onKeyDown}
        />
      </div>
      {hint && <span className="field__hint">{hint}</span>}
      {showList && (
        <ul className="combobox__list" id={listId} role="listbox" aria-label="לקוחות מתאימים">
          {options.map((option, index) => (
            <li
              key={option.id}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              className="combobox__option"
              onMouseDown={event => { event.preventDefault(); choose(option); }}
              onMouseEnter={() => setActive(index)}
            >
              <span>{shortName(option.name)}</span>
              <small className="ltr">{option.identifier}</small>
            </li>
          ))}
          {!options.length && <li className="combobox__empty" role="presentation">{searching ? 'מחפשים…' : 'לא מצאנו לקוח כזה.'}</li>}
        </ul>
      )}
    </div>
  );
}
