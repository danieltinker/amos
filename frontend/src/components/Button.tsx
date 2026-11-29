import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { Icon, type IconName } from './Icon';

type Variant = 'primary' | 'secondary' | 'quiet' | 'danger';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  icon?: IconName;
  busy?: boolean;
  large?: boolean;
  full?: boolean;
  children: ReactNode;
}

export function Button({ variant = 'primary', icon, busy, large, full, className, children, disabled, type, ...rest }: ButtonProps) {
  const classes = ['btn'];
  if (variant !== 'primary') classes.push('btn--' + variant);
  if (large) classes.push('btn--large');
  if (full) classes.push('btn--full');
  if (busy) classes.push('btn--busy');
  if (className) classes.push(className);
  return (
    <button
      type={type ?? 'button'}
      className={classes.join(' ')}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {icon && <Icon name={icon} />}
      {children}
    </button>
  );
}

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName;
  label: string;
}

export function IconButton({ icon, label, className, type, ...rest }: IconButtonProps) {
  return (
    <button type={type ?? 'button'} className={'icon-btn ' + (className ?? '')} aria-label={label} title={label} {...rest}>
      <Icon name={icon} />
    </button>
  );
}
