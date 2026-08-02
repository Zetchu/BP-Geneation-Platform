/**
 * EntrepreneurPublicProfilePage — visible at /entrepreneurs/:id.
 *
 * For investors: shows the entrepreneur's name/company/industry/description,
 * a follow action (Follow / Pending / Following), and the BP list with
 * teaser + tags + visibility pill. Clicking an unlocked BP opens the
 * existing read-only investor BP view; locked BPs show a "Request access"
 * CTA when followship-tier.
 *
 * For admins: full visibility into all BPs (including private), and direct
 * "Open" links into the existing investor BP read endpoint.
 */

import { useEffect, useState, useCallback } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Building2,
  Loader2,
  Briefcase,
  Globe2,
  UsersRound,
  Lock,
  ArrowRight,
  CheckCircle2,
  Clock,
  UserPlus,
  AlertTriangle,
  Tag as TagIcon,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import {
  getEntrepreneurProfile,
  requestFollow,
  type EntrepreneurProfile,
  type EntrepreneurProfileBP,
} from '../services/investorApi';
import { UserMenu } from '../components/UserMenu';
import { toast } from '../components/Toast';
import { usePersonaAccent } from '../hooks';

export function EntrepreneurPublicProfilePage() {
  // Investor/admin-only route with no chat provider — same reason as above.
  usePersonaAccent('forest');
  const { entrepreneurId } = useParams<{ entrepreneurId: string }>();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [profile, setProfile] = useState<EntrepreneurProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ status: number; message: string } | null>(
    null,
  );
  const [requesting, setRequesting] = useState(false);

  const investorId = user?.role === 'investor' ? user.profile_id : null;

  const refresh = useCallback(async () => {
    if (!entrepreneurId) return;
    setLoading(true);
    setError(null);
    try {
      const p = await getEntrepreneurProfile(entrepreneurId);
      setProfile(p);
    } catch (err: unknown) {
      const e = err as {
        response?: { status?: number; data?: { detail?: string } };
        message?: string;
      };
      setError({
        status: e.response?.status ?? 0,
        message: e.response?.data?.detail || e.message || 'Failed to load profile',
      });
    } finally {
      setLoading(false);
    }
  }, [entrepreneurId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleFollow = async () => {
    if (!investorId || !entrepreneurId) {
      toast.error('Only investors can follow entrepreneurs');
      return;
    }
    setRequesting(true);
    try {
      await requestFollow(investorId, entrepreneurId);
      toast.success('Follow request sent');
      await refresh();
    } catch (err) {
      console.error('Follow request failed:', err);
      toast.error('Could not send follow request');
    } finally {
      setRequesting(false);
    }
  };

  const handleOpenBP = (bpId: string) => {
    if (!investorId) {
      // admin path — same investor view works since admins bypass visibility
      // gates server-side. Use admin's "view-as-investor" route... or fall back
      // to the entrepreneur workspace.
      if (user?.role === 'admin' && entrepreneurId) {
        navigate(`/workspace/${entrepreneurId}/${bpId}`);
        return;
      }
      toast.error('Only investors can open BPs from this view');
      return;
    }
    navigate(`/investor/${investorId}/bp/${bpId}`);
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-ink-faint" />
      </div>
    );
  }

  if (error || !profile) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center p-8 bg-bg-subtle">
        <AlertTriangle className="w-12 h-12 text-danger mb-4" />
        <h1 className="text-xl font-semibold text-ink mb-2">
          {error?.status === 404
            ? 'Entrepreneur not found'
            : 'Could not load profile'}
        </h1>
        <p className="text-sm text-ink-muted mb-6">
          {error?.message ?? ''}
        </p>
        <button
          onClick={() => navigate(-1)}
          className="text-sm bg-bg-elev border border-border-strong hover:bg-bg-subtle px-4 py-2 rounded-lg"
        >
          Go back
        </button>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg-canvas">
      <header className="bg-bg-subtle border-b border-border sticky top-0 z-10">
        <div className="max-w-5xl mx-auto px-6 py-3 flex items-center gap-3">
          <button
            onClick={() => navigate(-1)}
            className="p-2 hover:bg-bg-muted rounded-lg"
            title="Back"
          >
            <ArrowLeft className="w-4 h-4 text-ink-subtle" />
          </button>
          <div className="text-sm text-ink-subtle">Entrepreneur profile</div>
          <div className="ml-auto">
            <UserMenu />
          </div>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-6 py-8">
        {/* Profile header */}
        <section className="bg-bg-elev rounded-2xl shadow-sm border border-border p-6 mb-6">
          <div className="flex items-start gap-4">
            <div className="w-16 h-16 rounded-full bg-accent-soft flex items-center justify-center shrink-0">
              <Building2 className="w-7 h-7 text-accent-text" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-start justify-between gap-3 flex-wrap">
                <div className="min-w-0">
                  {/* Serif for the person's name — same editorial register as
                      the investor console greeting and the section headers. */}
                  <h1
                    className="hero-display text-ink"
                    style={{ fontSize: 30, margin: 0 }}
                  >
                    {profile.name}
                  </h1>
                  <div className="text-sm text-ink-subtle mt-1">
                    {profile.company && <span>{profile.company}</span>}
                    {profile.company && profile.industry && <span> · </span>}
                    {profile.industry && <span>{profile.industry}</span>}
                  </div>
                </div>
                {investorId && (
                  <FollowAction
                    status={profile.follow_status}
                    busy={requesting}
                    onClick={handleFollow}
                  />
                )}
              </div>
              {profile.description ? (
                <p className="text-sm text-ink-muted mt-3 leading-relaxed">
                  {profile.description}
                </p>
              ) : (
                <p className="text-xs italic text-ink-faint mt-3">
                  No description on file.
                </p>
              )}
            </div>
          </div>
        </section>

        {/* BPs */}
        <section>
          <h2 className="text-lg font-semibold text-ink-muted mb-3 flex items-center gap-2">
            <Briefcase className="w-5 h-5 text-ink-subtle" />
            Business plans
            <span className="text-xs text-ink-faint font-normal">
              ({profile.bps.length})
            </span>
          </h2>
          {profile.bps.length === 0 ? (
            <div className="bg-bg-elev border border-dashed border-border-strong rounded-xl p-10 text-center text-sm text-ink-subtle">
              This entrepreneur hasn't shared any business plans yet.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {profile.bps.map((bp) => (
                <ProfileBPCard
                  key={bp.id}
                  bp={bp}
                  followStatus={profile.follow_status}
                  onOpen={() => handleOpenBP(bp.id)}
                  onRequestAccess={handleFollow}
                  requestingFollow={requesting}
                />
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function FollowAction({
  status,
  busy,
  onClick,
}: {
  status: 'pending' | 'active' | 'denied' | null;
  busy: boolean;
  onClick: () => void;
}) {
  if (status === 'active') {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-success-soft text-success px-3 py-1.5 rounded-full font-medium">
        <CheckCircle2 className="w-3.5 h-3.5" /> Following
      </span>
    );
  }
  if (status === 'pending') {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-warn-soft text-warn px-3 py-1.5 rounded-full font-medium">
        <Clock className="w-3.5 h-3.5" /> Request pending
      </span>
    );
  }
  return (
    <button
      onClick={onClick}
      disabled={busy}
      className="inline-flex items-center gap-1.5 text-xs bg-accent hover:bg-accent-hover disabled:opacity-50 text-white px-3 py-1.5 rounded-full font-medium"
    >
      {busy ? (
        <Loader2 className="w-3.5 h-3.5 animate-spin" />
      ) : (
        <UserPlus className="w-3.5 h-3.5" />
      )}
      {status === 'denied' ? 'Re-request access' : 'Follow'}
    </button>
  );
}

function ProfileBPCard({
  bp,
  followStatus,
  onOpen,
  onRequestAccess,
  requestingFollow,
}: {
  bp: EntrepreneurProfileBP;
  followStatus: 'pending' | 'active' | 'denied' | null;
  onOpen: () => void;
  onRequestAccess: () => void;
  requestingFollow: boolean;
}) {
  return (
    <article className="bg-bg-elev border border-border rounded-xl p-4">
      <div className="flex items-start justify-between gap-2 mb-2">
        <h3 className="text-base font-semibold text-ink min-w-0 truncate">
          {bp.title}
        </h3>
        <VisibilityPill tier={bp.visibility} />
      </div>

      {bp.teaser_md ? (
        <p className="text-xs text-ink-muted mb-3 line-clamp-3">{bp.teaser_md}</p>
      ) : (
        <p className="text-[11px] italic text-ink-faint mb-3">
          No teaser provided.
        </p>
      )}

      {bp.tags.length > 0 && (
        <div className="flex flex-wrap gap-1 mb-3">
          {bp.tags.slice(0, 6).map((t) => (
            <span
              key={`${t.namespace}:${t.value}`}
              className="inline-flex items-center gap-0.5 text-[10px] bg-bg-muted text-ink-subtle px-1.5 py-0.5 rounded-full"
            >
              <TagIcon className="w-2.5 h-2.5" />
              {t.value}
            </span>
          ))}
          {bp.tags.length > 6 && (
            <span className="text-[10px] text-ink-faint self-center">
              +{bp.tags.length - 6}
            </span>
          )}
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        {bp.can_open ? (
          <button
            onClick={onOpen}
            className="inline-flex items-center gap-1 text-xs bg-accent hover:bg-accent-hover text-white px-3 py-1.5 rounded font-medium"
          >
            Open BP
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        ) : bp.locked_reason === 'followship_no_follow' ? (
          followStatus === 'pending' ? (
            <span className="text-xs text-warn inline-flex items-center gap-1">
              <Clock className="w-3.5 h-3.5" /> Awaiting approval
            </span>
          ) : (
            <button
              onClick={onRequestAccess}
              disabled={requestingFollow}
              className="inline-flex items-center gap-1 text-xs bg-bg-elev border border-accent/40 text-accent-text hover:bg-accent-soft px-3 py-1.5 rounded font-medium disabled:opacity-50"
            >
              <UserPlus className="w-3.5 h-3.5" />
              Request access
            </button>
          )
        ) : (
          <span className="text-xs text-ink-faint inline-flex items-center gap-1">
            <Lock className="w-3.5 h-3.5" /> Private
          </span>
        )}
      </div>
    </article>
  );
}

function VisibilityPill({
  tier,
}: {
  tier: 'private' | 'followship' | 'public';
}) {
  if (tier === 'public') {
    return (
      <span className="pill pill-public shrink-0">
        <Globe2 className="w-3 h-3" /> Public
      </span>
    );
  }
  if (tier === 'followship') {
    return (
      <span className="pill pill-followship shrink-0">
        <UsersRound className="w-3 h-3" /> Followship
      </span>
    );
  }
  return (
    <span className="pill pill-neutral shrink-0">
      <Lock className="w-3 h-3" /> Private
    </span>
  );
}
