/**
 * EntrepreneurHomePage — post-login landing for entrepreneurs.
 *
 * Layout:
 *   AppBar (sticky)
 *   Hero strip — serif greeting + day label + 4-up stats grid (44px serif)
 *   Two-column main:
 *     left  — My business plans (filter chips + list cards)
 *     right — Investor access (pending requests + active followers)
 */

import { useEffect, useMemo, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Plus,
  Loader2,
  ArrowRight,
  Sparkle,
  Users,
  Inbox,
  FileText,
  Lock,
  Globe2,
  UsersRound,
  Tag as TagIcon,
  Clock,
  Check,
  X,
  Briefcase,
  Upload,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { getEntrepreneur, getBPTags } from '../services/api';
import {
  listPendingFollowRequests,
  listActiveFollowers,
  acceptFollow,
  denyFollow,
  revokeFollow,
  type PendingFollowRequest,
  type ActiveFollower,
} from '../services/investorApi';
import { AppBar } from '../components/AppBar';
import { Avatar } from '../components/Avatar';
import { VizPill } from '../components/VizPill';
import { Sparkline } from '../components/Sparkline';
import { toast } from '../components/Toast';

interface BPSummary {
  id: string;
  title: string;
  status?: string;
  visibility?: 'private' | 'followship' | 'public';
  teaser_md?: string | null;
  created_at?: string;
}

type Filter = 'all' | 'private' | 'followship' | 'public';

export function EntrepreneurHomePage() {
  const navigate = useNavigate();
  const { user, profile, loading: authLoading } = useAuth();

  const [bps, setBps] = useState<BPSummary[]>([]);
  const [pending, setPending] = useState<PendingFollowRequest[]>([]);
  const [active, setActive] = useState<ActiveFollower[]>([]);
  const [tagsByBp, setTagsByBp] = useState<
    Record<string, { namespace: string; value: string }[]>
  >({});
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<Filter>('all');
  const [busyId, setBusyId] = useState<string | null>(null);

  const entrepreneurId = user?.profile_id ?? null;
  const entrepreneurName =
    (profile && 'name' in profile && profile.name) || 'there';
  const entrepreneurCompany =
    (profile && 'company' in profile && profile.company) || null;

  const refresh = useCallback(async () => {
    // Hard-fail silently when we have no entrepreneur profile to load —
    // this is the path admins (or session glitches) take when they land
    // here without `profile_id`. Without this guard, `loading` stays at
    // its initial `true` and the page hangs on the spinner. Now we
    // resolve `loading` to false and the empty state below renders.
    if (!entrepreneurId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const [ent, p, a] = await Promise.all([
        getEntrepreneur(entrepreneurId),
        listPendingFollowRequests(entrepreneurId).catch(() => ({
          requests: [] as PendingFollowRequest[],
        })),
        listActiveFollowers(entrepreneurId).catch(() => ({
          followers: [] as ActiveFollower[],
        })),
      ]);
      const cleanBps = (
        (ent as { business_plans?: BPSummary[] }).business_plans ?? []
      ).filter((b) => b && b.id);
      setBps(cleanBps);
      setPending(p.requests);
      setActive(a.followers);

      const tagPairs = await Promise.all(
        cleanBps.map((bp) =>
          getBPTags(bp.id)
            .then((t) => [bp.id, t] as const)
            .catch(
              () =>
                [bp.id, [] as { namespace: string; value: string }[]] as const,
            ),
        ),
      );
      setTagsByBp(Object.fromEntries(tagPairs));
    } catch (err) {
      console.error('Home fetch failed:', err);
      toast.error('Could not load your home');
    } finally {
      setLoading(false);
    }
  }, [entrepreneurId]);

  useEffect(() => {
    if (entrepreneurId) refresh();
  }, [refresh, entrepreneurId]);

  const stats = useMemo(
    () => ({
      bpCount: bps.length,
      privateCount: bps.filter((b) => b.visibility === 'private').length,
      followshipCount: bps.filter((b) => b.visibility === 'followship').length,
      publicCount: bps.filter((b) => b.visibility === 'public').length,
      activeCount: active.length,
      pendingCount: pending.length,
    }),
    [bps, active, pending],
  );

  const filteredBPs = useMemo(() => {
    if (filter === 'all') return bps;
    return bps.filter((b) => b.visibility === filter);
  }, [bps, filter]);

  const todayLabel = useMemo(() => {
    const d = new Date();
    const days = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
    const months = [
      'JAN',
      'FEB',
      'MAR',
      'APR',
      'MAY',
      'JUN',
      'JUL',
      'AUG',
      'SEP',
      'OCT',
      'NOV',
      'DEC',
    ];
    return `${days[d.getDay()]} · ${months[d.getMonth()]} ${d.getDate()}`;
  }, []);

  const handleAccept = async (investorId: string, name: string) => {
    if (!entrepreneurId) return;
    setBusyId(investorId);
    try {
      await acceptFollow(entrepreneurId, investorId);
      toast.success(`${name} now has followship access`);
      await refresh();
    } catch {
      toast.error('Could not accept request');
    } finally {
      setBusyId(null);
    }
  };

  const handleDeny = async (investorId: string, name: string) => {
    if (!entrepreneurId) return;
    setBusyId(investorId);
    try {
      await denyFollow(entrepreneurId, investorId);
      toast.success(`Denied ${name}`);
      await refresh();
    } catch {
      toast.error('Could not deny request');
    } finally {
      setBusyId(null);
    }
  };

  const handleRevoke = async (investorId: string, name: string) => {
    if (!entrepreneurId) return;
    if (!confirm(`Revoke ${name}'s access?`)) return;
    setBusyId(investorId);
    try {
      await revokeFollow(entrepreneurId, investorId);
      toast.success(`Revoked ${name}`);
      await refresh();
    } catch {
      toast.error('Could not revoke');
    } finally {
      setBusyId(null);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-bg-subtle">
        <Loader2 className="w-7 h-7 animate-spin text-ink-faint" />
      </div>
    );
  }

  if (!entrepreneurId) {
    const isAdmin = user?.role === 'admin';
    return (
      <div className="min-h-screen flex items-center justify-center bg-bg-subtle p-8">
        <div className="text-center max-w-sm">
          <div
            className="font-mono tracking-widest-em text-ink-faint"
            style={{ fontSize: 10, marginBottom: 10 }}
          >
            {isAdmin ? 'ADMIN VIEW' : 'NO PROFILE'}
          </div>
          <h1
            className="text-ink m-0"
            style={{ fontSize: 22, fontWeight: 500, marginBottom: 8 }}
          >
            {isAdmin
              ? 'This page is for entrepreneurs'
              : 'No entrepreneur profile attached'}
          </h1>
          <p className="text-ink-muted m-0" style={{ fontSize: 13, marginBottom: 18 }}>
            {isAdmin
              ? "You're signed in as an admin — return to the admin dashboard to continue."
              : 'Your account exists but has no entrepreneur profile. An admin must attach one.'}
          </p>
          <button
            onClick={() => navigate(isAdmin ? '/admin' : '/login')}
            className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity"
            style={{ height: 30, padding: '0 14px', fontSize: 12, fontWeight: 500 }}
          >
            {isAdmin ? 'Open admin dashboard' : 'Sign in differently'}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg-subtle thin-scroll">
      <AppBar
        right={
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded-sm bg-bg border border-border-strong hover:bg-bg-subtle text-ink"
            style={{ height: 26, padding: '0 8px', fontSize: 12, fontWeight: 500 }}
          >
            <Upload className="w-3 h-3" /> Data Room
          </button>
        }
      />

      {/* Hero strip */}
      <section
        className="bg-bg border-b border-border"
        style={{ paddingBlock: 32 }}
      >
        <div
          className="mx-auto"
          style={{ maxWidth: 1080, paddingInline: 32 }}
        >
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div
                className="tracking-widest-em text-ink-faint"
                style={{ fontSize: 10, marginBottom: 8 }}
              >
                {todayLabel}
              </div>
              <h1 className="hero-display" style={{ fontSize: 38, margin: 0, marginBottom: 6 }}>
                Welcome back,{' '}
                <em className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
                  {entrepreneurName.split(' ')[0]}
                </em>
                .
              </h1>
              <p className="text-ink-muted m-0" style={{ fontSize: 14 }}>
                {stats.bpCount === 0
                  ? "Let's start your first plan. The agent is ready when you are."
                  : `${stats.bpCount} plan${stats.bpCount === 1 ? '' : 's'} · ${stats.activeCount} active follower${stats.activeCount === 1 ? '' : 's'}${stats.pendingCount ? ` · ${stats.pendingCount} pending request${stats.pendingCount === 1 ? '' : 's'}` : ''}.`}
                {entrepreneurCompany && ` Working on ${entrepreneurCompany}.`}
              </p>
            </div>
            <div className="flex gap-2">
              {bps[0] && (
                <button
                  type="button"
                  onClick={() => navigate(`/workspace/${entrepreneurId}/${bps[0].id}`)}
                  className="inline-flex items-center gap-1.5 rounded-sm bg-bg border border-border-strong hover:bg-bg-subtle text-ink"
                  style={{
                    height: 32,
                    padding: '0 12px',
                    fontSize: 13,
                    fontWeight: 500,
                  }}
                >
                  <Sparkle className="w-3.5 h-3.5" /> Resume draft
                </button>
              )}
              <button
                type="button"
                onClick={() => navigate(`/workspace/${entrepreneurId}`)}
                className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity"
                style={{
                  height: 32,
                  padding: '0 12px',
                  fontSize: 13,
                  fontWeight: 500,
                }}
              >
                <Plus className="w-3.5 h-3.5" /> New plan
              </button>
            </div>
          </div>

          {/* Stats grid */}
          <div
            className="grid border-t border-border"
            style={{
              gridTemplateColumns: 'repeat(4, 1fr)',
              marginTop: 28,
              paddingTop: 20,
            }}
          >
            <Stat
              n={String(stats.bpCount)}
              label="Business plans"
              sub={`${stats.privateCount} private · ${stats.followshipCount} followship · ${stats.publicCount} public`}
            />
            <Stat
              n={String(stats.activeCount)}
              label="Active followers"
              sub={
                stats.activeCount === 0
                  ? 'No followers yet'
                  : active
                      .slice(0, 3)
                      .map((a) => a.investor_name.split(' ')[0])
                      .join(', ')
              }
            />
            <Stat
              n={String(stats.pendingCount)}
              label="Pending requests"
              sub={
                stats.pendingCount === 0
                  ? 'No new requests'
                  : pending[0]?.requested_at
                    ? `oldest: ${formatRelative(pending[0].requested_at)}`
                    : ''
              }
              highlight={stats.pendingCount > 0}
            />
            <Stat
              n={String(
                Object.values(tagsByBp).reduce((acc, t) => acc + t.length, 0),
              )}
              label="Tags applied"
              sub="across all BPs"
            />
          </div>
        </div>
      </section>

      <main
        className="mx-auto grid"
        style={{
          maxWidth: 1080,
          padding: '28px 32px 48px',
          gridTemplateColumns: '1.4fr 1fr',
          gap: 24,
        }}
      >
        {/* ─── My business plans ──────────────────────────────────── */}
        <section>
          <SectionHeader
            title="My business plans"
            count={bps.length}
            right={
              <div className="flex gap-1">
                {(['all', 'private', 'followship', 'public'] as Filter[]).map(
                  (f) => (
                    <button
                      key={f}
                      onClick={() => setFilter(f)}
                      className={`rounded-md transition-colors ${
                        filter === f
                          ? 'bg-bg-muted text-ink font-medium'
                          : 'text-ink-faint hover:text-ink hover:bg-bg-muted'
                      }`}
                      style={{
                        height: 26,
                        padding: '0 8px',
                        fontSize: 12,
                      }}
                    >
                      {f.charAt(0).toUpperCase() + f.slice(1)}
                    </button>
                  ),
                )}
              </div>
            }
          />

          {filteredBPs.length === 0 ? (
            <EmptyBPs
              hasAny={bps.length > 0}
              onCreate={() => navigate(`/workspace/${entrepreneurId}`)}
            />
          ) : (
            <div className="flex flex-col gap-2.5">
              {filteredBPs.map((bp) => (
                <BPListCard
                  key={bp.id}
                  bp={bp}
                  tags={tagsByBp[bp.id] ?? []}
                  primary={bp === filteredBPs[0]}
                  onClick={() =>
                    navigate(`/workspace/${entrepreneurId}/${bp.id}`)
                  }
                />
              ))}
            </div>
          )}
        </section>

        {/* ─── Investor access (right column) ────────────────────── */}
        <section className="flex flex-col gap-5">
          <div>
            <SectionHeader
              title="Pending requests"
              count={pending.length}
              right={null}
            />
            {pending.length === 0 ? (
              <div
                className="bg-bg border border-dashed border-border text-ink-faint text-center"
                style={{ borderRadius: 12, padding: 20, fontSize: 13 }}
              >
                No pending requests.
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {pending.map((req) => (
                  <PendingRow
                    key={req.investor_id}
                    req={req}
                    busy={busyId === req.investor_id}
                    onAccept={() =>
                      handleAccept(req.investor_id, req.investor_name)
                    }
                    onDeny={() => handleDeny(req.investor_id, req.investor_name)}
                  />
                ))}
              </div>
            )}
          </div>

          <div>
            <SectionHeader
              title="Active investors"
              count={active.length}
              right={null}
            />
            {active.length === 0 ? (
              <div
                className="bg-bg border border-dashed border-border text-ink-faint text-center"
                style={{ borderRadius: 12, padding: 20, fontSize: 13 }}
              >
                No active investors yet.
              </div>
            ) : (
              <div className="bg-bg border border-border" style={{ borderRadius: 12 }}>
                {active.map((f, i) => (
                  <ActiveRow
                    key={f.investor_id}
                    f={f}
                    busy={busyId === f.investor_id}
                    onRevoke={() => handleRevoke(f.investor_id, f.investor_name)}
                    last={i === active.length - 1}
                  />
                ))}
              </div>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function Stat({
  n,
  label,
  sub,
  highlight,
}: {
  n: string;
  label: string;
  sub?: string;
  highlight?: boolean;
}) {
  return (
    <div
      className="border-r border-border last:border-r-0"
      style={{ paddingRight: 20, paddingLeft: 20 }}
    >
      <div className="flex items-baseline gap-2.5">
        <span
          className="stat-num"
          style={{
            color: highlight ? 'var(--c-accent)' : 'var(--c-text)',
          }}
        >
          {n}
        </span>
        {/* small sparkline only when relevant — placeholder data; real metric history = future scope */}
        {!highlight && Number(n) > 0 && (
          <Sparkline
            data={[2, 3, 4, 4, 5, Math.max(2, Number(n) - 1), Number(n)]}
            width={40}
            height={14}
            color="var(--c-border-strong)"
          />
        )}
      </div>
      <div
        className="tracking-widest-em text-ink-faint"
        style={{ fontSize: 10, marginTop: 6 }}
      >
        {label}
      </div>
      {sub && (
        <div className="text-ink-muted truncate" style={{ fontSize: 11.5, marginTop: 4 }}>
          {sub}
        </div>
      )}
    </div>
  );
}

function SectionHeader({
  title,
  count,
  right,
}: {
  title: string;
  count: number;
  right: React.ReactNode;
}) {
  return (
    <div
      className="flex items-baseline justify-between"
      style={{ marginBottom: 10 }}
    >
      <h2 className="m-0 flex items-baseline gap-2 font-medium text-ink" style={{ fontSize: 15 }}>
        {title}
        <span className="text-ink-faint font-mono" style={{ fontSize: 11 }}>
          {String(count).padStart(2, '0')}
        </span>
      </h2>
      {right}
    </div>
  );
}

function BPListCard({
  bp,
  tags,
  primary,
  onClick,
}: {
  bp: BPSummary;
  tags: { namespace: string; value: string }[];
  primary?: boolean;
  onClick: () => void;
}) {
  const tier = bp.visibility ?? 'private';
  return (
    <button
      onClick={onClick}
      className="bg-bg border border-border hover:border-border-strong hover:shadow-sm transition-all text-left flex gap-4 group"
      style={{ borderRadius: 12, padding: 16 }}
    >
      <div
        className="rounded-md shrink-0 grid place-items-center text-ink"
        style={{
          width: 40,
          height: 40,
          background: tier === 'public' ? 'var(--c-public-soft)' : tier === 'followship' ? 'var(--c-followship-soft)' : 'var(--c-bg-muted)',
        }}
      >
        <Briefcase
          className="w-4 h-4"
          style={{
            color:
              tier === 'public'
                ? 'var(--c-public)'
                : tier === 'followship'
                  ? 'var(--c-followship)'
                  : 'var(--c-private)',
          }}
        />
      </div>

      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2 mb-1.5 flex-wrap">
          <h3
            className="m-0 truncate"
            style={{
              fontSize: primary ? 16 : 15,
              fontWeight: 600,
              letterSpacing: '-0.01em',
            }}
          >
            {bp.title}
          </h3>
          <VizPill tier={tier} size="xs" />
          {primary && (
            <span className="pill pill-accent" style={{ fontSize: 10 }}>
              Latest
            </span>
          )}
        </div>
        {bp.teaser_md ? (
          <p
            className="m-0 text-ink-muted line-clamp-2"
            style={{ fontSize: 12.5, lineHeight: 1.5 }}
          >
            {bp.teaser_md}
          </p>
        ) : (
          <p
            className="m-0 text-ink-faint italic"
            style={{ fontSize: 12 }}
          >
            No teaser yet — write one to attract investors at a glance.
          </p>
        )}
        {tags.length > 0 && (
          <div className="flex flex-wrap gap-1 mt-2">
            {tags.slice(0, 5).map((t) => (
              <span
                key={`${t.namespace}:${t.value}`}
                className="pill pill-neutral"
                style={{ fontSize: 10, padding: '1px 7px' }}
              >
                <span
                  className="font-mono text-ink-faint"
                  style={{ marginRight: 3 }}
                >
                  {t.namespace}:
                </span>
                {t.value}
              </span>
            ))}
            {tags.length > 5 && (
              <span className="text-ink-faint self-center" style={{ fontSize: 10 }}>
                +{tags.length - 5}
              </span>
            )}
          </div>
        )}
      </div>

      <ArrowRight className="w-4 h-4 text-ink-faint group-hover:text-ink shrink-0 self-center" />
    </button>
  );
}

function PendingRow({
  req,
  busy,
  onAccept,
  onDeny,
}: {
  req: PendingFollowRequest;
  busy: boolean;
  onAccept: () => void;
  onDeny: () => void;
}) {
  return (
    <div
      className="bg-bg border border-border"
      style={{ borderRadius: 12, padding: 14 }}
    >
      <div className="flex items-start gap-3">
        <Avatar name={req.investor_name} size={32} />
        <div className="flex-1 min-w-0">
          <div className="font-medium text-ink truncate" style={{ fontSize: 13 }}>
            {req.investor_name}
          </div>
          {req.firm && (
            <div className="text-ink-faint truncate" style={{ fontSize: 11 }}>
              {req.firm}
            </div>
          )}
          {req.message && (
            <p
              className="m-0 mt-1.5 text-ink-muted italic border-l-2 border-accent-muted pl-2"
              style={{ fontSize: 11.5, lineHeight: 1.4 }}
            >
              "{req.message}"
            </p>
          )}
          <div
            className="text-ink-faint font-mono mt-1.5"
            style={{ fontSize: 10 }}
          >
            {req.requested_at ? formatRelative(req.requested_at) : ''}
          </div>
        </div>
      </div>
      <div className="flex gap-1.5 mt-2.5">
        <button
          onClick={onAccept}
          disabled={busy}
          className="flex-1 inline-flex items-center justify-center gap-1 rounded-sm bg-accent text-white hover:bg-accent-hover disabled:opacity-50 transition-colors"
          style={{ height: 28, fontSize: 12, fontWeight: 500 }}
        >
          {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
          Approve
        </button>
        <button
          onClick={onDeny}
          disabled={busy}
          className="inline-flex items-center justify-center gap-1 rounded-sm bg-bg border border-border-strong text-ink-muted hover:bg-bg-subtle transition-colors disabled:opacity-50"
          style={{ height: 28, padding: '0 10px', fontSize: 12, fontWeight: 500 }}
        >
          <X className="w-3 h-3" />
          Decline
        </button>
      </div>
    </div>
  );
}

function ActiveRow({
  f,
  busy,
  onRevoke,
  last,
}: {
  f: ActiveFollower;
  busy: boolean;
  onRevoke: () => void;
  last: boolean;
}) {
  return (
    <div
      className={`flex items-center gap-3 ${last ? '' : 'border-b border-border'}`}
      style={{ padding: 12 }}
    >
      <Avatar name={f.investor_name} size={28} />
      <div className="flex-1 min-w-0">
        <div className="font-medium text-ink truncate" style={{ fontSize: 12.5 }}>
          {f.investor_name}
        </div>
        <div className="text-ink-faint truncate" style={{ fontSize: 11 }}>
          {f.firm}
          {f.source === 'entrepreneur_invite' && (
            <span className="text-success ml-1.5">· you invited</span>
          )}
        </div>
      </div>
      <button
        type="button"
        onClick={onRevoke}
        disabled={busy}
        className="text-ink-faint hover:text-danger transition-colors disabled:opacity-50"
        style={{ fontSize: 11 }}
        title="Revoke access"
      >
        Revoke
      </button>
    </div>
  );
}

function EmptyBPs({
  hasAny,
  onCreate,
}: {
  hasAny: boolean;
  onCreate: () => void;
}) {
  return (
    <div
      className="bg-bg border border-dashed border-border text-center"
      style={{ borderRadius: 12, padding: 40 }}
    >
      <FileText className="w-8 h-8 text-ink-faint mx-auto mb-3" />
      <h3 className="m-0 font-medium text-ink" style={{ fontSize: 15, marginBottom: 4 }}>
        {hasAny ? 'No plans match this filter' : 'No business plans yet'}
      </h3>
      <p
        className="m-0 mx-auto text-ink-muted"
        style={{ fontSize: 13, maxWidth: 360, marginBottom: 16 }}
      >
        {hasAny
          ? 'Try a different visibility filter, or start a new plan.'
          : 'Open the workspace to start your first one with the AI co-author.'}
      </p>
      <button
        onClick={onCreate}
        className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity"
        style={{
          height: 32,
          padding: '0 12px',
          fontSize: 13,
          fontWeight: 500,
        }}
      >
        <Sparkle className="w-3.5 h-3.5" /> Build my first BP
      </button>
    </div>
  );
}

function formatRelative(iso: string): string {
  const then = new Date(iso).getTime();
  if (isNaN(then)) return '';
  const diff = Date.now() - then;
  const m = Math.round(diff / 60_000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 7) return `${d}d ago`;
  return new Date(iso).toLocaleDateString();
}

void [Users, Inbox, Lock, Globe2, UsersRound, TagIcon, Clock];
