/**
 * FollowRequestPanel — entrepreneur-side panel surfaced near a BP.
 *
 * Two sections:
 *   - Pending requests   → Accept / Deny each
 *   - Active followers   → Revoke (downgrade to status='denied')
 *
 * Refreshes itself after each action so the entrepreneur sees the new state.
 * Polls (light) on mount only — no WebSocket plumbing for v1.
 */

import { useEffect, useState, useCallback } from 'react';
import {
  Inbox,
  Loader2,
  Check,
  X,
  UsersRound,
  Building2,
  Mail,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import {
  acceptFollow,
  denyFollow,
  revokeFollow,
  listPendingFollowRequests,
  listActiveFollowers,
  type PendingFollowRequest,
  type ActiveFollower,
} from '../services/investorApi';
import { toast } from './Toast';
import { confirmDialog } from './ConfirmDialog';

interface Props {
  entrepreneurId: string;
}

export function FollowRequestPanel({ entrepreneurId }: Props) {
  const [pending, setPending] = useState<PendingFollowRequest[]>([]);
  const [active, setActive] = useState<ActiveFollower[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [open, setOpen] = useState(true);
  const [showActive, setShowActive] = useState(false);

  const refresh = useCallback(async () => {
    if (!entrepreneurId) return;
    try {
      const [p, a] = await Promise.all([
        listPendingFollowRequests(entrepreneurId),
        listActiveFollowers(entrepreneurId),
      ]);
      setPending(p.requests);
      setActive(a.followers);
    } catch (err) {
      console.error('Failed to fetch follow data:', err);
    }
  }, [entrepreneurId]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    refresh().finally(() => {
      if (alive) setLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [refresh]);

  const handleAccept = async (investorId: string, name: string) => {
    setBusyId(investorId);
    try {
      await acceptFollow(entrepreneurId, investorId);
      toast.success(`Granted access to ${name}`);
      await refresh();
    } catch (err) {
      console.error('Accept failed:', err);
      toast.error('Could not accept request');
    } finally {
      setBusyId(null);
    }
  };

  const handleDeny = async (investorId: string, name: string) => {
    setBusyId(investorId);
    try {
      await denyFollow(entrepreneurId, investorId);
      toast.success(`Denied request from ${name}`);
      await refresh();
    } catch (err) {
      console.error('Deny failed:', err);
      toast.error('Could not deny request');
    } finally {
      setBusyId(null);
    }
  };

  const handleRevoke = async (investorId: string, name: string) => {
    const ok = await confirmDialog({
      title: `Revoke ${name}'s access?`,
      description: 'They will no longer see followship-tier BPs.',
      destructive: true,
    });
    if (!ok) return;
    setBusyId(investorId);
    try {
      await revokeFollow(entrepreneurId, investorId);
      toast.success(`Revoked access for ${name}`);
      await refresh();
    } catch (err) {
      console.error('Revoke failed:', err);
      toast.error('Could not revoke access');
    } finally {
      setBusyId(null);
    }
  };

  const totalCount = pending.length + active.length;

  return (
    <div className="border border-border rounded-lg bg-bg-elev">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium text-ink-muted hover:bg-bg-subtle rounded-t-lg"
      >
        <span className="flex items-center gap-2">
          <Inbox className="w-4 h-4 text-ink-subtle" />
          Investor access
          {pending.length > 0 && (
            <span className="bg-viz-followship-soft text-viz-followship text-[10px] px-1.5 py-0.5 rounded-full font-semibold">
              {pending.length} pending
            </span>
          )}
          {pending.length === 0 && totalCount > 0 && (
            <span className="text-xs text-ink-faint font-normal">
              {active.length} {active.length === 1 ? 'follower' : 'followers'}
            </span>
          )}
        </span>
        {open ? (
          <ChevronDown className="w-4 h-4 text-ink-faint" />
        ) : (
          <ChevronRight className="w-4 h-4 text-ink-faint" />
        )}
      </button>

      {open && (
        <div className="border-t border-border p-3 space-y-3">
          {loading ? (
            <div className="flex items-center justify-center py-4 text-xs text-ink-subtle">
              <Loader2 className="w-4 h-4 animate-spin mr-2" /> Loading…
            </div>
          ) : (
            <>
              {/* Pending */}
              {pending.length === 0 ? (
                <div className="text-xs text-ink-faint py-2 text-center">
                  No pending follow requests.
                </div>
              ) : (
                <div className="space-y-2">
                  {pending.map((req) => (
                    <div
                      key={req.investor_id}
                      className="border border-viz-followship/30 rounded-md p-2.5 bg-viz-followship-soft/30"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium text-ink truncate">
                            {req.investor_name}
                          </div>
                          {req.firm && (
                            <div className="flex items-center gap-1 text-[11px] text-ink-subtle mt-0.5">
                              <Building2 className="w-3 h-3" />
                              <span className="truncate">{req.firm}</span>
                            </div>
                          )}
                          {req.email && (
                            <div className="flex items-center gap-1 text-[11px] text-ink-subtle mt-0.5">
                              <Mail className="w-3 h-3" />
                              <span className="truncate">{req.email}</span>
                            </div>
                          )}
                          {req.message && (
                            <div className="mt-1.5 text-[11px] text-ink-muted italic border-l-2 border-viz-followship/30 pl-2">
                              "{req.message}"
                            </div>
                          )}
                        </div>
                        <div className="flex flex-col gap-1 shrink-0">
                          <button
                            type="button"
                            onClick={() =>
                              handleAccept(req.investor_id, req.investor_name)
                            }
                            disabled={busyId === req.investor_id}
                            className="flex items-center gap-1 px-2 py-1 text-[11px] font-medium bg-success hover:bg-success/90 text-white rounded transition-colors disabled:opacity-50"
                          >
                            {busyId === req.investor_id ? (
                              <Loader2 className="w-3 h-3 animate-spin" />
                            ) : (
                              <Check className="w-3 h-3" />
                            )}
                            Accept
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              handleDeny(req.investor_id, req.investor_name)
                            }
                            disabled={busyId === req.investor_id}
                            className="flex items-center gap-1 px-2 py-1 text-[11px] font-medium bg-bg-elev border border-border-strong hover:bg-bg-subtle text-ink-muted rounded transition-colors disabled:opacity-50"
                          >
                            <X className="w-3 h-3" />
                            Deny
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Active followers (collapsible subsection) */}
              {active.length > 0 && (
                <div className="border-t border-border pt-2">
                  <button
                    type="button"
                    onClick={() => setShowActive((s) => !s)}
                    className="flex items-center gap-1.5 text-[11px] text-ink-subtle hover:text-ink-muted"
                  >
                    {showActive ? (
                      <ChevronDown className="w-3 h-3" />
                    ) : (
                      <ChevronRight className="w-3 h-3" />
                    )}
                    <UsersRound className="w-3 h-3" />
                    Active followers ({active.length})
                  </button>

                  {showActive && (
                    <div className="mt-2 space-y-1.5">
                      {active.map((f) => (
                        <div
                          key={f.investor_id}
                          className="flex items-center justify-between gap-2 px-2 py-1.5 text-xs bg-bg-subtle rounded"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="text-ink truncate font-medium">
                              {f.investor_name}
                            </div>
                            {f.firm && (
                              <div className="text-[10px] text-ink-subtle truncate">
                                {f.firm}
                                {f.source === 'entrepreneur_invite' && (
                                  <span className="ml-1 text-success">
                                    · invited by you
                                  </span>
                                )}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              handleRevoke(f.investor_id, f.investor_name)
                            }
                            disabled={busyId === f.investor_id}
                            className="text-[10px] text-danger hover:text-danger/80 hover:underline disabled:opacity-50"
                          >
                            {busyId === f.investor_id ? '...' : 'Revoke'}
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
