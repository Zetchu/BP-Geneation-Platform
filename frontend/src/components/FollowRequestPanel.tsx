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
    if (!confirm(`Revoke ${name}'s access? They will no longer see followship-tier BPs.`)) {
      return;
    }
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
    <div className="border border-gray-200 rounded-lg bg-white">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 rounded-t-lg"
      >
        <span className="flex items-center gap-2">
          <Inbox className="w-4 h-4 text-gray-500" />
          Investor access
          {pending.length > 0 && (
            <span className="bg-blue-100 text-blue-700 text-[10px] px-1.5 py-0.5 rounded-full font-semibold">
              {pending.length} pending
            </span>
          )}
          {pending.length === 0 && totalCount > 0 && (
            <span className="text-xs text-gray-400 font-normal">
              {active.length} {active.length === 1 ? 'follower' : 'followers'}
            </span>
          )}
        </span>
        {open ? (
          <ChevronDown className="w-4 h-4 text-gray-400" />
        ) : (
          <ChevronRight className="w-4 h-4 text-gray-400" />
        )}
      </button>

      {open && (
        <div className="border-t border-gray-100 p-3 space-y-3">
          {loading ? (
            <div className="flex items-center justify-center py-4 text-xs text-gray-500">
              <Loader2 className="w-4 h-4 animate-spin mr-2" /> Loading…
            </div>
          ) : (
            <>
              {/* Pending */}
              {pending.length === 0 ? (
                <div className="text-xs text-gray-400 py-2 text-center">
                  No pending follow requests.
                </div>
              ) : (
                <div className="space-y-2">
                  {pending.map((req) => (
                    <div
                      key={req.investor_id}
                      className="border border-gray-200 rounded-md p-2.5 bg-blue-50/30"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium text-gray-900 truncate">
                            {req.investor_name}
                          </div>
                          {req.firm && (
                            <div className="flex items-center gap-1 text-[11px] text-gray-500 mt-0.5">
                              <Building2 className="w-3 h-3" />
                              <span className="truncate">{req.firm}</span>
                            </div>
                          )}
                          {req.email && (
                            <div className="flex items-center gap-1 text-[11px] text-gray-500 mt-0.5">
                              <Mail className="w-3 h-3" />
                              <span className="truncate">{req.email}</span>
                            </div>
                          )}
                          {req.message && (
                            <div className="mt-1.5 text-[11px] text-gray-600 italic border-l-2 border-blue-200 pl-2">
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
                            className="flex items-center gap-1 px-2 py-1 text-[11px] font-medium bg-emerald-600 hover:bg-emerald-700 text-white rounded transition-colors disabled:opacity-50"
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
                            className="flex items-center gap-1 px-2 py-1 text-[11px] font-medium bg-white border border-gray-300 hover:bg-gray-50 text-gray-700 rounded transition-colors disabled:opacity-50"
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
                <div className="border-t border-gray-100 pt-2">
                  <button
                    type="button"
                    onClick={() => setShowActive((s) => !s)}
                    className="flex items-center gap-1.5 text-[11px] text-gray-500 hover:text-gray-700"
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
                          className="flex items-center justify-between gap-2 px-2 py-1.5 text-xs bg-gray-50 rounded"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="text-gray-900 truncate font-medium">
                              {f.investor_name}
                            </div>
                            {f.firm && (
                              <div className="text-[10px] text-gray-500 truncate">
                                {f.firm}
                                {f.source === 'entrepreneur_invite' && (
                                  <span className="ml-1 text-emerald-600">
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
                            className="text-[10px] text-red-600 hover:text-red-800 hover:underline disabled:opacity-50"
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
