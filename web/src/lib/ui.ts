import { writable } from 'svelte/store';

/**
 * Shared, global UI feedback: the toast live region and the native confirmation dialog.
 * The design requirements (§7.6, §7.7, §9) make one toast region and one dialog the
 * standard for the application, so pages call these helpers instead of rendering local
 * banners or `window.confirm`.
 */

export type ToastTone = 'default' | 'danger' | 'success';

export interface ToastMessage {
  id: number;
  text: string;
  tone: ToastTone;
}

export const toasts = writable<ToastMessage[]>([]);

const TOAST_MS = 6000;
const MAX_TOASTS = 3;
const timers = new Map<number, ReturnType<typeof setTimeout>>();
let nextId = 1;

/** Announce a message through the live region. Queue messages replace the oldest. */
export function notify(text: string, tone: ToastTone = 'default'): void {
  if (!text) return;
  const id = nextId++;
  toasts.update((list) => [...list.slice(-(MAX_TOASTS - 1)), { id, text, tone }]);
  timers.set(
    id,
    setTimeout(() => dismissToast(id), TOAST_MS),
  );
}

export function dismissToast(id: number): void {
  const timer = timers.get(id);
  if (timer) clearTimeout(timer);
  timers.delete(id);
  toasts.update((list) => list.filter((toast) => toast.id !== id));
}

export interface ConfirmOptions {
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}

export interface ConfirmRequest extends ConfirmOptions {
  resolve: (confirmed: boolean) => void;
}

export const confirmRequest = writable<ConfirmRequest | null>(null);

/** Ask for confirmation in the shared native dialog; resolves false on cancel/Escape. */
export function confirmAction(options: ConfirmOptions): Promise<boolean> {
  return new Promise((resolve) => {
    confirmRequest.set({ ...options, resolve });
  });
}

/** Settle the open confirmation exactly once; both buttons and Escape land here. */
export function settleConfirm(confirmed: boolean): void {
  confirmRequest.update((request) => {
    request?.resolve(confirmed);
    return null;
  });
}
