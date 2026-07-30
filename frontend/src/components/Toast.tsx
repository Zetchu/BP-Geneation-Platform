import { useEffect, useState } from 'react';
import { CheckCircle2, AlertCircle, Info, X } from 'lucide-react';

export type ToastKind = 'success' | 'error' | 'info';

export interface ToastItem {
  id: string;
  kind: ToastKind;
  message: string;
  duration?: number;
}

type Listener = (items: ToastItem[]) => void;

let items: ToastItem[] = [];
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l([...items]));
}

function remove(id: string) {
  items = items.filter((t) => t.id !== id);
  emit();
}

export function toast(message: string, kind: ToastKind = 'info', duration = 3500) {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  const item: ToastItem = { id, kind, message, duration };
  items = [...items, item];
  emit();
  if (duration > 0) {
    setTimeout(() => remove(id), duration);
  }
  return id;
}

toast.success = (m: string, d?: number) => toast(m, 'success', d);
toast.error = (m: string, d?: number) => toast(m, 'error', d ?? 5000);
toast.info = (m: string, d?: number) => toast(m, 'info', d);
toast.dismiss = (id: string) => remove(id);

const STYLES: Record<ToastKind, { bg: string; text: string; Icon: typeof CheckCircle2 }> = {
  success: { bg: 'bg-success-soft border-success/30', text: 'text-success', Icon: CheckCircle2 },
  error: { bg: 'bg-danger-soft border-danger/30', text: 'text-danger', Icon: AlertCircle },
  info: { bg: 'bg-info-soft border-info/30', text: 'text-info', Icon: Info },
};

export function ToastContainer() {
  const [list, setList] = useState<ToastItem[]>(items);

  useEffect(() => {
    listeners.add(setList);
    return () => {
      listeners.delete(setList);
    };
  }, []);

  if (!list.length) return null;

  return (
    <div className="fixed bottom-4 right-4 z-[9999] flex flex-col gap-2 max-w-sm w-full pointer-events-none">
      {list.map((t) => {
        const style = STYLES[t.kind];
        const Icon = style.Icon;
        return (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-3 px-4 py-3 border rounded-lg shadow-lg ${style.bg} ${style.text} animate-in slide-in-from-right-5 fade-in duration-200`}
            role="status"
          >
            <Icon className="w-5 h-5 flex-shrink-0 mt-0.5" />
            <div className="flex-1 text-sm leading-snug">{t.message}</div>
            <button
              onClick={() => remove(t.id)}
              className="flex-shrink-0 opacity-60 hover:opacity-100 transition-opacity"
              aria-label="Dismiss"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
