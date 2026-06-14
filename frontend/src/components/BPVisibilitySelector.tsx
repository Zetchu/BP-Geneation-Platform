/**
 * BPVisibilitySelector — entrepreneur-side control to set who can see a BP.
 *
 * Three tiers:
 *   - Private     (default; only the entrepreneur)
 *   - Followship  (visible to investors with an active follow)
 *   - Public      (visible to all investors on the platform)
 *
 * Renders as a standalone button next to the BP-options pencil. The button
 * shows an Eye icon + the current tier label, colour-coded by tier. Click
 * opens a popover with the three options. Optimistic update + rollback.
 */

import { useEffect, useState, useRef } from 'react';
import { Globe2, Lock, UsersRound, Loader2, Eye } from 'lucide-react';
import {
  getBPVisibility,
  setBPVisibility,
  type Visibility,
} from '../services/investorApi';
import { toast } from './Toast';

interface Props {
  bpId: string;
}

const TIER_META: Record<
  Visibility,
  {
    label: string;
    description: string;
    icon: typeof Globe2;
    /** Tailwind classes for the inline button when this tier is active. */
    btn: string;
    /** Tailwind classes for the icon in the dropdown when not selected. */
    iconTone: string;
  }
> = {
  private: {
    label: 'Private',
    description: 'Only you',
    icon: Lock,
    btn: 'border-gray-300 text-gray-700 hover:bg-gray-50',
    iconTone: 'text-gray-500',
  },
  followship: {
    label: 'Followship',
    description: 'Approved investors only',
    icon: UsersRound,
    btn: 'border-blue-300 bg-blue-50 text-blue-700 hover:bg-blue-100',
    iconTone: 'text-blue-600',
  },
  public: {
    label: 'Public',
    description: 'Visible to all investors',
    icon: Globe2,
    btn: 'border-emerald-300 bg-emerald-50 text-emerald-700 hover:bg-emerald-100',
    iconTone: 'text-emerald-600',
  },
};

export function BPVisibilitySelector({ bpId }: Props) {
  const [current, setCurrent] = useState<Visibility | null>(null);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getBPVisibility(bpId)
      .then((r) => {
        if (alive) setCurrent(r.visibility);
      })
      .catch(() => {
        if (alive) setCurrent('private');
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [bpId]);

  // Close on outside click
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

  const change = async (next: Visibility) => {
    if (next === current || updating) return;
    const prev = current;
    setCurrent(next); // optimistic
    setUpdating(true);
    setOpen(false);
    try {
      await setBPVisibility(bpId, next);
      toast.success(`Visibility set to ${TIER_META[next].label}`);
    } catch (err) {
      console.error('Failed to set visibility:', err);
      setCurrent(prev); // rollback
      toast.error('Could not update visibility');
    } finally {
      setUpdating(false);
    }
  };

  if (loading) {
    return (
      <div className="inline-flex items-center gap-1.5 px-3 py-2 border border-gray-200 rounded-lg text-xs text-gray-400">
        <Loader2 className="w-3.5 h-3.5 animate-spin" /> Visibility…
      </div>
    );
  }

  const tier = current ?? 'private';
  const meta = TIER_META[tier];

  return (
    <div className="relative" ref={wrapRef}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        disabled={updating}
        title={`Visibility: ${meta.label} — ${meta.description}`}
        className={`inline-flex items-center gap-1.5 px-3 py-2 border rounded-lg text-sm font-medium transition-colors disabled:opacity-60 ${meta.btn}`}
      >
        <Eye className="w-4 h-4" />
        <span>{meta.label}</span>
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-60 bg-white border rounded-lg shadow-lg z-40 p-1.5">
          <div className="text-[11px] font-medium uppercase tracking-wide text-gray-500 px-2 pt-1 pb-1.5">
            Who can see this BP
          </div>
          <div className="space-y-0.5">
            {(Object.keys(TIER_META) as Visibility[]).map((t) => {
              const m = TIER_META[t];
              const Icon = m.icon;
              const active = t === tier;
              return (
                <button
                  key={t}
                  type="button"
                  disabled={updating}
                  onClick={() => change(t)}
                  className={`w-full flex items-center gap-2 px-2 py-1.5 text-xs rounded transition-colors text-left ${
                    active
                      ? 'bg-primary/10 text-primary font-medium'
                      : 'hover:bg-gray-50 text-gray-700'
                  }`}
                >
                  <Icon className={`w-3.5 h-3.5 ${active ? '' : m.iconTone}`} />
                  <span className="flex-1">
                    <div className="text-xs leading-tight">{m.label}</div>
                    <div className="text-[10px] text-gray-400 leading-tight">
                      {m.description}
                    </div>
                  </span>
                  {active && (
                    <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
