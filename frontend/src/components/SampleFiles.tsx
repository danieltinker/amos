import { useState } from 'react';
import { simulator } from '../api';
import { useLoad } from '../lib/hooks';
import { Button } from './Button';
import { Icon } from './Icon';

/** Test environment only: add a synthetic sample document as if it had been chosen from disk. */
export function SampleFiles({ onAdd }: { onAdd: (files: File[]) => void }) {
  const fixtures = useLoad(() => simulator.fixtures(), []);
  const [loading, setLoading] = useState('');

  async function add(id: string, filename: string) {
    setLoading(id);
    try {
      const blob = await simulator.fixtureBlob(id);
      onAdd([new File([blob], filename, { type: blob.type || 'application/pdf' })]);
    } finally {
      setLoading('');
    }
  }

  if (!fixtures.data?.length) return null;
  return (
    <details className="disclosure samples">
      <summary><Icon name="chevron" size={16} />קבצי דוגמה לבדיקה</summary>
      <div className="samples__list">
        {fixtures.data.map(item => (
          <Button key={item.id} variant="secondary" busy={loading === item.id} onClick={() => add(item.id, item.filename)}>{item.label}</Button>
        ))}
      </div>
    </details>
  );
}
