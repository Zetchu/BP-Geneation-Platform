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
    btn: 'border-border-strong text-ink-muted hover:bg-bg-subtle',
    iconTone: 'text-viz-private',
  },
  followship: {
    label: 'Followship',
    description: 'Approved investors only',
    icon: UsersRound,
    btn: 'border-viz-followship/30 bg-viz-followship-soft text-viz-followship hover:bg-viz-followship-soft/70',
    iconTone: 'text-viz-followship',
  },
  public: {
    label: 'Public',
    description: 'Visible to all investors',
    icon: Globe2,
    btn: 'border-viz-public/30 bg-viz-public-soft text-viz-public hover:bg-viz-public-soft/70',
    iconTone: 'text-viz-public',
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

  // Matches the resolved button exactly (28px / text-xs / rounded-sm) so the
  // header doesn't reflow when visibility loads.
  if (loading) {
    return (
      <div
        className="inline-flex items-center gap-1.5 px-2.5 border border-border rounded-sm text-xs text-ink-faint"
        style={{ height: 28 }}
      >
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
        // Fixed 28px height / text-xs / rounded-sm to match the Investor Pack
        // and plan-menu buttons beside it. It previously sized itself from
        // py-2 + text-sm (~38px) with rounded-lg, so it stood ~10px taller and
        // visibly rounder than its neighbours.
        className={`inline-flex items-center gap-1.5 px-2.5 border rounded-sm text-xs font-medium transition-colors disabled:opacity-60 ${meta.btn}`}
        style={{ height: 28 }}
      >
        <Eye className="w-3.5 h-3.5" />
        <span>{meta.label}</span>
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-60 bg-bg-overlay border border-border rounded-lg shadow-lg z-40 p-1.5">
          <div className="text-[11px] font-medium uppercase tracking-wide text-ink-subtle px-2 pt-1 pb-1.5">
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
                      ? 'bg-accent-soft text-accent-text font-medium'
                      : 'hover:bg-bg-subtle text-ink-muted'
                  }`}
                >
                  <Icon className={`w-3.5 h-3.5 ${active ? '' : m.iconTone}`} />
                  <span className="flex-1">
                    <div className="text-xs leading-tight">{m.label}</div>
                    <div className="text-[10px] text-ink-faint leading-tight">
                      {m.description}
                    </div>
                  </span>
                  {active && (
                    <span className="w-1.5 h-1.5 rounded-full bg-accent" />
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
