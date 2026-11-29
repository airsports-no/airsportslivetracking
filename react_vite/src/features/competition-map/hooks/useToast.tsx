import React, { useState, useCallback, useRef } from 'react';
import { createPortal } from 'react-dom';
import { getPortalRoot } from '../../../utils/portalRoot';

export interface ToastMessage {
  id: string;
  message: string;
  html?: boolean;
  type: 'success' | 'error' | 'info' | 'warning';
}

interface ToastContainerProps {
  toasts: ToastMessage[];
  removeToast: (id: string) => void;
  // Where the toasts stack (DaisyUI classes); the top right unless the page has something there
  placement?: string;
}

const ToastContainer: React.FC<ToastContainerProps> = ({ toasts, removeToast, placement = 'toast-top toast-end' }) => {
  return createPortal(
    <div className={`toast ${placement} z-[9999]`}>
      {toasts.map(toast => (
        <div key={toast.id} className={`alert alert-${toast.type} shadow-lg`}>
          <div>
            {toast.html ? <span dangerouslySetInnerHTML={{ __html: toast.message }} /> : <span>{toast.message}</span>}
          </div>
          <div className="flex-none">
            <button className="btn btn-sm btn-ghost" onClick={() => removeToast(toast.id)}>✕</button>
          </div>
        </div>
      ))}
    </div>,
    getPortalRoot()
  );
};

export function useToast() {
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const toastId = useRef(0);

  const removeToast = useCallback((id: string) => {
    setToasts(prev => prev.filter(toast => toast.id !== id));
  }, []);

  const showToast = useCallback((message: string, type: ToastMessage['type'] = 'info', duration: number = 15000, html: boolean = false) => {
    const id = String(toastId.current++);
    const newToast: ToastMessage = { id, message, type, html };
    // The same message is not shown twice at once: the one that is up stays
    setToasts(prev => (prev.some(toast => toast.message === message && toast.type === type) ? prev : [...prev, newToast]));

    setTimeout(() => {
      removeToast(id);
    }, duration);
  }, [removeToast]);

  return { toasts, showToast, removeToast, ToastContainer };
}
