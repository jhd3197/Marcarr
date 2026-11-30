import { useEffect, useId, useRef, type ReactNode } from 'react';
import type { UnsavedGuardTransaction } from './hooks.js';

export type ConfirmDialogProps = {
  open: boolean;
  title: string;
  message?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** When true, the confirm button uses the danger style (`--kit-danger`), not the accent. */
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

/** A themed, accessible confirm dialog. Replaces `window.confirm()` in the kit. */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = 'OK',
  cancelLabel = 'Cancel',
  danger = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId();
  const messageId = useId();
  const confirmRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    confirmRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onCancel]);

  if (!open) return null;
  return (
    <div className="msk-dialog-backdrop" onClick={onCancel}>
      <div
        className="msk-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={message ? messageId : undefined}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={titleId} className="msk-dialog-title">{title}</h2>
        {message ? <div id={messageId} className="msk-dialog-body">{message}</div> : null}
        <div className="msk-dialog-actions">
          <button type="button" className="msk-btn" onClick={onCancel}>{cancelLabel}</button>
          <button
            ref={confirmRef}
            type="button"
            className={danger ? "msk-btn msk-danger" : "msk-btn msk-pri"}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export type UnsavedChangesDialogProps = {
  transaction: UnsavedGuardTransaction | null;
  /** Called after Leave or Cancel, so the parent can clear the transaction. */
  onResolved?: () => void;
  title?: string;
  message?: ReactNode;
  leaveLabel?: string;
  cancelLabel?: string;
};

/** Built-in Leave / Cancel prompt for `useUnsavedGuard`. */
export function UnsavedChangesDialog({
  transaction,
  onResolved,
  title = 'Leave settings?',
  message = 'You have unsaved changes. Leave this page?',
  leaveLabel = 'Leave',
  cancelLabel = 'Cancel',
}: UnsavedChangesDialogProps) {
  return (
    <ConfirmDialog
      open={!!transaction}
      title={title}
      message={message}
      confirmLabel={leaveLabel}
      cancelLabel={cancelLabel}
      onConfirm={() => { transaction?.proceed(); onResolved?.(); }}
      onCancel={() => { transaction?.reset(); onResolved?.(); }}
    />
  );
}
