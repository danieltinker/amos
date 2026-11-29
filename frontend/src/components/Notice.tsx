import type { ReactNode } from 'react';
import { Icon, type IconName } from './Icon';

type Kind = 'info' | 'warn' | 'error' | 'ok';

const KIND_ICON: Record<Kind, IconName> = { info: 'info', warn: 'alert', error: 'alert', ok: 'checkCircle' };

export function Notice({ kind = 'info', children, action }: { kind?: Kind; children: ReactNode; action?: ReactNode }) {
  return (
    <div className={'notice notice--' + kind} role={kind === 'error' ? 'alert' : undefined}>
      <Icon name={KIND_ICON[kind]} />
      <div className="grow">{children}</div>
      {action}
    </div>
  );
}
