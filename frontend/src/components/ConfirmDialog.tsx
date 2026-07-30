/**
 * confirmDialog — Promise-based replacement for window.confirm(), styled
 * with the app's own Dialog primitive (focus-trapped, Escape-to-close,
 * theme-aware) instead of the unstyled native browser prompt.
 *
 * Singleton pattern mirrors Toast.tsx: `confirmDialog()` can be called from
 * anywhere; <ConfirmDialogHost /> (mounted once in App.tsx) renders it.
 *
 *   const ok = await confirmDialog({ title: 'Delete this?', destructive: true });
 *   if (!ok) return;
 */

import { useEffect, useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from './ui/dialog';
import { Button } from './ui/button';

export interface ConfirmOptions {
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
}

interface PendingConfirm extends ConfirmOptions {
  resolve: (value: boolean) => void;
}

type Listener = (pending: PendingConfirm | null) => void;

let current: PendingConfirm | null = null;
const listeners = new Set<Listener>();

function emit() {
  listeners.forEach((l) => l(current));
}

export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
  return new Promise((resolve) => {
    current = { ...options, resolve };
    emit();
  });
}

function settle(value: boolean) {
  current?.resolve(value);
  current = null;
  emit();
}

export function ConfirmDialogHost() {
  const [pending, setPending] = useState<PendingConfirm | null>(current);

  useEffect(() => {
    listeners.add(setPending);
    return () => {
      listeners.delete(setPending);
    };
  }, []);

  return (
    <Dialog
      open={pending !== null}
      onOpenChange={(open) => {
        if (!open) settle(false);
      }}
    >
      {pending && (
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>{pending.title}</DialogTitle>
            {pending.description && (
              <DialogDescription>{pending.description}</DialogDescription>
            )}
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              size="sm"
              onClick={() => settle(false)}
            >
              {pending.cancelLabel ?? 'Cancel'}
            </Button>
            <Button
              variant={pending.destructive ? 'danger' : 'primary'}
              size="sm"
              onClick={() => settle(true)}
            >
              {pending.confirmLabel ?? 'Confirm'}
            </Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}
