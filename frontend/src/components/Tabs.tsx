import { useRef, type KeyboardEvent } from 'react';

export interface TabItem<K extends string | number> {
  id: K;
  label: string;
  count?: number;
}

interface TabsProps<K extends string | number> {
  items: TabItem<K>[];
  value: K;
  onChange: (id: K) => void;
  label: string;
  idPrefix: string;
  variant?: 'line' | 'segmented';
}

/** WAI-ARIA tabs with arrow-key movement. In RTL the left arrow moves to the next tab. */
export function Tabs<K extends string | number>({ items, value, onChange, label, idPrefix, variant = 'line' }: TabsProps<K>) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function move(event: KeyboardEvent, index: number) {
    const keys: Record<string, number> = { ArrowLeft: 1, ArrowRight: -1, Home: -index, End: items.length - 1 - index };
    const step = keys[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const next = (index + step + items.length) % items.length;
    refs.current[next]?.focus();
    onChange(items[next].id);
  }

  return (
    <div className={variant === 'segmented' ? 'segmented' : 'tabs'} role="tablist" aria-label={label}>
      {items.map((item, index) => {
        const selected = item.id === value;
        return (
          <button
            key={String(item.id)}
            ref={node => { refs.current[index] = node; }}
            type="button"
            role="tab"
            id={`${idPrefix}-tab-${item.id}`}
            aria-controls={`${idPrefix}-panel`}
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            className="tab"
            onClick={() => onChange(item.id)}
            onKeyDown={event => move(event, index)}
          >
            {item.label}
            {item.count !== undefined && <span className="tab__count">{item.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function tabPanelProps(idPrefix: string, value: string | number) {
  return { role: 'tabpanel' as const, id: `${idPrefix}-panel`, 'aria-labelledby': `${idPrefix}-tab-${value}` };
}
