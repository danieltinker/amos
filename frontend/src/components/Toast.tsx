import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react';
import { IconButton } from './Button';
import { Icon } from './Icon';

interface ToastAction {
  label: string;
  run: () => void;
}

interface ToastItem {
  id: number;
  text: string;
  error: boolean;
  action?: ToastAction;
}

type Notify = (text: string, options?: { error?: boolean; action?: ToastAction }) => void;

const ToastContext = createContext<Notify>(() => undefined);

export function useToast(): Notify {
  return useContext(ToastContext);
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const counter = useRef(0);

  const dismiss = useCallback((id: number) => setItems(list => list.filter(item => item.id !== id)), []);

  const notify = useCallback<Notify>((text, options) => {
    counter.current += 1;
    const id = counter.current;
    setItems(list => [...list.slice(-2), { id, text, error: Boolean(options?.error), action: options?.action }]);
    window.setTimeout(() => dismiss(id), options?.error ? 9000 : options?.action ? 10000 : 5500);
  }, [dismiss]);

  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div className="toast-region" role="status" aria-live="polite">
        {items.map(item => (
          <div key={item.id} className={'toast' + (item.error ? ' toast--error' : '')}>
            <Icon name={item.error ? 'alert' : 'check'} />
            <span className="grow">{item.text}</span>
            {item.action && (
              <button type="button" className="toast__action" onClick={() => { item.action!.run(); dismiss(item.id); }}>{item.action.label}</button>
            )}
            <IconButton icon="close" label="סגירת ההודעה" onClick={() => dismiss(item.id)} />
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
