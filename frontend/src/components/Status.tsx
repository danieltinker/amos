import type { Tone } from '../lib/copy';
import { Icon, type IconName } from './Icon';

const TONE_ICON: Record<Tone, IconName> = {
  missing: 'circle',
  received: 'arrowDown',
  approved: 'checkCircle',
  attention: 'alert',
  neutral: 'minus',
  busy: 'clock',
};

/** A status is always an icon plus words; colour only reinforces it. */
export function Status({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={'status tone-' + tone}>
      {tone === 'busy' ? <span className="spinner" aria-hidden="true" /> : <Icon name={TONE_ICON[tone]} size={16} />}
      {label}
    </span>
  );
}
