/**
 * UserMenu — caret-only dropdown trigger. The avatar + name + subtitle are
 * rendered inline in AppBar; this component is the menu only.
 */

import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronDown, LogOut, Loader2, Settings } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

export function UserMenu() {
  const navigate = useNavigate();
  const { user, profile, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [open]);

  if (!user) return null;

  const handleLogout = async () => {
    setBusy(true);
    try {
      await logout();
      navigate('/', { replace: true });
    } finally {
      setBusy(false);
    }
  };

  const displayName =
    (profile && 'name' in profile && profile.name) || user.email || 'You';

  return (
    <div className="relative" ref={wrapRef}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors"
        style={{ width: 26, height: 26 }}
        title="Account"
        aria-label="Account menu"
      >
        <ChevronDown className="w-3.5 h-3.5" />
      </button>

      {open && (
        <div
          className="absolute right-0 mt-2 w-64 bg-bg-overlay border border-border rounded-lg shadow-lg z-50 p-1"
          style={{ animation: 'fade-up 160ms ease-out both' }}
        >
          <div className="px-3 py-2 border-b border-border">
            <div className="text-[13px] font-medium text-ink truncate">
              {displayName}
            </div>
            {user.email && (
              <div className="text-[11px] text-ink-faint truncate font-mono">
                {user.email}
              </div>
            )}
            <div className="text-[10px] tracking-widest-em text-ink-faint mt-1">
              {user.role}
              {user.auth_mode === 'service' && (
                <span className="ml-1.5 text-warn normal-case tracking-normal">
                  · service auth
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={() => {
              setOpen(false);
              navigate('/app');
            }}
            className="w-full flex items-center gap-2 px-3 py-1.5 text-[12px] text-ink-muted hover:text-ink hover:bg-bg-muted rounded transition-colors"
          >
            <Settings className="w-3.5 h-3.5" />
            Go to home
          </button>
          <button
            type="button"
            onClick={handleLogout}
            disabled={busy}
            className="w-full flex items-center gap-2 px-3 py-1.5 text-[12px] text-danger hover:bg-danger-soft rounded transition-colors disabled:opacity-50"
          >
            {busy ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <LogOut className="w-3.5 h-3.5" />
            )}
            Sign out
          </button>
        </div>
      )}
    </div>
  );
}
