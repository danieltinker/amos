import { useEffect, useId, useRef, type MouseEvent, type ReactNode } from 'react';
import { IconButton } from './Button';

interface DialogProps {
  title: string;
  onClose: () => void;
  size?: 'normal' | 'wide' | 'full';
  footer?: ReactNode;
  children: ReactNode;
  /** While true, Escape and the backdrop do not close the dialog (for example during an upload). */
  locked?: boolean;
  headerExtra?: ReactNode;
}

/** Open dialogs, innermost last. Only the innermost one answers Escape and Tab. */
const openDialogs: HTMLElement[] = [];

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex="0"]';

function visibleFocusables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(node => node.getClientRects().length > 0);
}

/** Keep Tab inside the dialog. */
function trapTab(event: KeyboardEvent, root: HTMLElement) {
  const nodes = visibleFocusables(root);
  if (!nodes.length) {
    event.preventDefault();
    root.focus();
    return;
  }
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  const active = document.activeElement;
  if (!active || !root.contains(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
    return;
  }
  if (event.shiftKey && (active === first || active === root)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

export function Dialog({ title, onClose, size = 'normal', footer, children, locked, headerExtra }: DialogProps) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const closeRef = useRef(onClose);
  const lockedRef = useRef(locked);
  closeRef.current = onClose;
  lockedRef.current = locked;

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const root = ref.current!;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const autofocus = root.querySelector<HTMLElement>('[data-autofocus]');
    (autofocus ?? root).focus();
    openDialogs.push(root);
    function onKey(event: KeyboardEvent) {
      if (openDialogs[openDialogs.length - 1] !== root) return;
      if (event.key === 'Escape' && !lockedRef.current) {
        event.preventDefault();
        event.stopPropagation();
        closeRef.current();
      }
      if (event.key === 'Tab') trapTab(event, root);
    }
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      openDialogs.splice(openDialogs.indexOf(root), 1);
      document.body.style.overflow = overflow;
      previous?.focus?.();
    };
  }, []);

  function onBackdrop(event: MouseEvent) {
    if (event.target === event.currentTarget && !locked) onClose();
  }

  const sizeClass = size === 'normal' ? '' : ' dialog--' + size;
  return (
    <div className="dialog-backdrop" onMouseDown={onBackdrop}>
      <div ref={ref} className={'dialog' + sizeClass} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <header className="dialog__header">
          <h2 id={titleId}>{title}</h2>
          {headerExtra}
          <IconButton icon="close" label="סגירה" onClick={onClose} disabled={locked} />
        </header>
        <div className="dialog__body">{children}</div>
        {footer && <footer className="dialog__footer">{footer}</footer>}
      </div>
    </div>
  );
}
