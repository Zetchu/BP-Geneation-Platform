/**
 * InvestorWorkspacePage — investor's home, tabbed.
 *
 * Default tab: **Entrepreneurs** (browse discoverable entrepreneurs).
 * Other tabs: **Business Plans** (visible-BP feed) and **Following**
 * (the investor's existing follows). The RAG search bar sits above all
 * tabs since it cuts across them. Artefacts panel sits below.
 */

import { useEffect, useState, useCallback } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  Building2,
  Globe2,
  UsersRound,
  ArrowRight,
  Inbox,
  Loader2,
  Clock,
  Lock,
  Filter,
  Search,
} from 'lucide-react';
import { InvestorSearchBar } from '../components/InvestorSearchBar';
import { InvestorArtefactsPanel } from '../components/InvestorArtefactsPanel';
import { EntrepreneurCard } from '../components/EntrepreneurCard';
import { AppBar } from '../components/AppBar';
import {
  getInvestor,
  listVisibleBPs,
  listFollowsForInvestor,
  discoverEntrepreneurs,
  type Investor,
  type VisibleBP,
  type FollowForInvestor,
  type DiscoverableEntrepreneur,
} from '../services/investorApi';
import { toast } from '../components/Toast';

type Tab = 'entrepreneurs' | 'bps' | 'following';

export function InvestorWorkspacePage() {
  const { investorId } = useParams<{ investorId: string }>();
  const navigate = useNavigate();
  const [investor, setInvestor] = useState<Investor | null>(null);
  const [bps, setBps] = useState<VisibleBP[]>([]);
  const [follows, setFollows] = useState<FollowForInvestor[]>([]);
  const [entrepreneurs, setEntrepreneurs] = useState<DiscoverableEntrepreneur[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('');
  // Seeded from the URL so the AppBar's "Following" tab can deep-link here
  // (?tab=following). Same pattern WorkspacePage uses for ?new=1.
  const [searchParams] = useSearchParams();
  const urlTab = searchParams.get('tab');
  const [tab, setTab] = useState<Tab>(
    urlTab === 'following' || urlTab === 'bps' ? urlTab : 'entrepreneurs',
  );

  const refresh = useCallback(async () => {
    if (!investorId) return;
    try {
      const [inv, feed, fol, ents] = await Promise.all([
        getInvestor(investorId),
        listVisibleBPs(investorId, { limit: 100 }),
        listFollowsForInvestor(investorId),
        discoverEntrepreneurs({ limit: 100 }).catch(() => ({
          count: 0,
          entrepreneurs: [] as DiscoverableEntrepreneur[],
        })),
      ]);
      setInvestor(inv);
      setBps(feed.bps);
      setFollows(fol.follows);
      setEntrepreneurs(ents.entrepreneurs);
    } catch (err) {
      console.error('Failed to load investor workspace:', err);
      toast.error('Could not load workspace');
    } finally {
      setLoading(false);
    }
  }, [investorId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Clicking "Following" in the AppBar while already on this page only
  // changes the query string — the component never remounts, so the
  // useState initialiser above wouldn't re-run.
  useEffect(() => {
    if (urlTab === 'following' || urlTab === 'bps' || urlTab === 'entrepreneurs') {
      setTab(urlTab);
    }
  }, [urlTab]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-accent" />
      </div>
    );
  }

  if (!investor) {
    return (
      <div className="min-h-screen flex items-center justify-center text-ink-muted">
        Investor not found.
      </div>
    );
  }

  const pendingCount = follows.filter((f) => f.status === 'pending').length;
  const activeCount = follows.filter((f) => f.status === 'active').length;
  const filterLower = filter.trim().toLowerCase();

  const filteredEntrepreneurs = filterLower
    ? entrepreneurs.filter((e) =>
        [e.name, e.company, e.industry, e.description]
          .filter(Boolean)
          .some((x) => (x as string).toLowerCase().includes(filterLower)),
      )
    : entrepreneurs;
  const filteredBps = filterLower
    ? bps.filter((b) =>
        [b.title, b.entrepreneur_name, b.company, b.industry]
          .filter(Boolean)
          .some((x) => (x as string).toLowerCase().includes(filterLower)),
      )
    : bps;
  const filteredFollows = filterLower
    ? follows.filter((f) =>
        [f.entrepreneur_name, f.company, f.status]
          .filter(Boolean)
          .some((x) => (x as string).toLowerCase().includes(filterLower)),
      )
    : follows;

  return (
    <div className="min-h-screen bg-bg-canvas thin-scroll">
      <AppBar
        right={
          <span className="text-ink-faint hidden md:inline" style={{ fontSize: 11 }}>
            <span className="font-mono text-ink">{activeCount}</span> active ·{' '}
            <span className="font-mono text-ink">{pendingCount}</span> pending
          </span>
        }
      />

      {/* Editorial greeting strip — chrome tone, so the content well below
          reads as a separate plane rather than one continuous white sheet. */}
      <section
        className="bg-bg-subtle border-b border-border"
        style={{ paddingBlock: 28 }}
      >
        <div className="mx-auto" style={{ maxWidth: 1080, paddingInline: 32 }}>
          <div
            className="tracking-widest-em text-ink-faint"
            style={{ fontSize: 10, marginBottom: 8 }}
          >
            INVESTOR CONSOLE
          </div>
          <h1 className="hero-display" style={{ fontSize: 36, margin: 0 }}>
            Welcome back,{' '}
            <em className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
              {investor.name.split(' ')[0]}
            </em>
            .
          </h1>
          <p className="text-ink-muted m-0" style={{ fontSize: 14, marginTop: 6 }}>
            {investor.firm
              ? `${investor.firm} · `
              : ''}
            {entrepreneurs.length} entrepreneur
            {entrepreneurs.length === 1 ? '' : 's'} discoverable · {bps.length}{' '}
            BP{bps.length === 1 ? '' : 's'} visible to you
          </p>
        </div>
      </section>

      <main
        className="mx-auto"
        style={{ maxWidth: 1080, paddingInline: 32, paddingBlock: 28 }}
      >
        {/* AI search */}
        {investorId && <InvestorSearchBar investorId={investorId} />}

        {/* Tabs */}
        <div className="bg-bg-elev rounded-xl border border-border shadow-sm overflow-hidden mb-4">
          <div className="flex items-center border-b border-border">
            <TabBtn
              active={tab === 'entrepreneurs'}
              onClick={() => setTab('entrepreneurs')}
              label="Entrepreneurs"
              count={entrepreneurs.length}
              icon={<Building2 className="w-4 h-4" />}
            />
            <TabBtn
              active={tab === 'bps'}
              onClick={() => setTab('bps')}
              label="Business plans"
              count={bps.length}
              icon={<Inbox className="w-4 h-4" />}
            />
            <TabBtn
              active={tab === 'following'}
              onClick={() => setTab('following')}
              label="Following"
              count={follows.length}
              icon={<UsersRound className="w-4 h-4" />}
              highlight={pendingCount > 0}
              highlightBadge={pendingCount}
            />
          </div>
          {/* Local filter */}
          <div className="px-3 py-2 flex items-center gap-2 text-ink-faint border-b border-border">
            <Filter className="w-4 h-4" />
            <input
              type="text"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter this tab…"
              className="flex-1 outline-none bg-transparent text-xs placeholder:text-ink-faint"
            />
            {filter && (
              <button
                onClick={() => setFilter('')}
                className="text-xs text-ink-faint hover:text-ink"
              >
                Clear
              </button>
            )}
          </div>
        </div>

        {/* Tab content */}
        {tab === 'entrepreneurs' && (
          <EntrepreneursTab
            items={filteredEntrepreneurs}
            allCount={entrepreneurs.length}
            hasFilter={Boolean(filter)}
            onOpen={(id) => navigate(`/entrepreneurs/${id}`)}
          />
        )}
        {tab === 'bps' && (
          <BPsTab
            items={filteredBps}
            allCount={bps.length}
            hasFilter={Boolean(filter)}
            onOpen={(id) => navigate(`/investor/${investorId}/bp/${id}`)}
          />
        )}
        {tab === 'following' && (
          <FollowingTab
            items={filteredFollows}
            allCount={follows.length}
            hasFilter={Boolean(filter)}
            onOpenEnt={(id) => navigate(`/entrepreneurs/${id}`)}
          />
        )}

        {/* Artefacts */}
        {investorId && (
          <div className="mt-8">
            <InvestorArtefactsPanel investorId={investorId} />
          </div>
        )}
      </main>
    </div>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function TabBtn({
  active,
  onClick,
  label,
  count,
  icon,
  highlight,
  highlightBadge,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  count: number;
  icon: React.ReactNode;
  highlight?: boolean;
  highlightBadge?: number;
}) {
  return (
    <button
      onClick={onClick}
      className={`flex-1 flex items-center justify-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
        active
          ? 'text-accent-text border-accent bg-accent-soft/50'
          : 'text-ink-muted border-transparent hover:bg-bg-subtle'
      }`}
    >
      {icon}
      {label}
      <span
        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${
          active ? 'bg-accent-muted text-accent-text' : 'bg-bg-muted text-ink-muted'
        }`}
      >
        {count}
      </span>
      {highlight && (highlightBadge ?? 0) > 0 && (
        <span className="text-[10px] font-bold bg-warn-soft text-warn px-1.5 py-0.5 rounded-full">
          {highlightBadge}
        </span>
      )}
    </button>
  );
}

function EntrepreneursTab({
  items,
  allCount,
  hasFilter,
  onOpen,
}: {
  items: DiscoverableEntrepreneur[];
  allCount: number;
  hasFilter: boolean;
  onOpen: (id: string) => void;
}) {
  if (items.length === 0) {
    return (
      <EmptyState
        icon={<Search className="w-10 h-10 text-ink-faint" />}
        title={
          hasFilter
            ? 'No entrepreneurs match your filter.'
            : 'No discoverable entrepreneurs yet.'
        }
        body={
          hasFilter
            ? `(${allCount} total)`
            : 'When entrepreneurs make their profile discoverable, they appear here.'
        }
      />
    );
  }
  return (
    <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
      {items.map((e) => (
        <EntrepreneurCard key={e.id} ent={e} onClick={() => onOpen(e.id)} />
      ))}
    </div>
  );
}

function BPsTab({
  items,
  allCount,
  hasFilter,
  onOpen,
}: {
  items: VisibleBP[];
  allCount: number;
  hasFilter: boolean;
  onOpen: (id: string) => void;
}) {
  if (items.length === 0) {
    if (hasFilter) {
      return (
        <EmptyState
          icon={<Search className="w-10 h-10 text-ink-faint" />}
          title="No BPs match your filter."
          body={`(${allCount} total)`}
        />
      );
    }
    return (
      <EmptyState
        icon={<Lock className="w-10 h-10 text-ink-faint" />}
        title="No business plans visible to you yet"
        body="Public-tier BPs appear here automatically. To see followship-tier BPs, follow the entrepreneur or accept their invite."
      />
    );
  }
  return (
    <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
      {items.map((bp) => (
        <BPCard key={bp.id} bp={bp} onClick={() => onOpen(bp.id)} />
      ))}
    </div>
  );
}

function FollowingTab({
  items,
  allCount,
  hasFilter,
  onOpenEnt,
}: {
  items: FollowForInvestor[];
  allCount: number;
  hasFilter: boolean;
  onOpenEnt: (id: string) => void;
}) {
  if (items.length === 0) {
    if (hasFilter) {
      return (
        <EmptyState
          icon={<Search className="w-10 h-10 text-ink-faint" />}
          title="No follows match your filter."
          body={`(${allCount} total)`}
        />
      );
    }
    return (
      <EmptyState
        icon={<UsersRound className="w-10 h-10 text-ink-faint" />}
        title="You're not following anyone yet"
        body="Open an entrepreneur's profile from the Entrepreneurs tab to follow them."
      />
    );
  }
  return (
    <div className="bg-bg-elev border border-border shadow-sm rounded-xl divide-y divide-border overflow-hidden">
      {items.map((f) => (
        <button
          key={f.entrepreneur_id}
          onClick={() => onOpenEnt(f.entrepreneur_id)}
          className="w-full px-4 py-3 flex items-center justify-between hover:bg-bg-muted text-left transition-colors"
        >
          <div className="min-w-0">
            <div className="text-sm font-medium text-ink truncate">
              {f.entrepreneur_name}
            </div>
            {f.company && (
              <div className="text-xs text-ink-muted truncate">{f.company}</div>
            )}
          </div>
          <FollowStatusBadge status={f.status} source={f.source} />
        </button>
      ))}
    </div>
  );
}

function BPCard({ bp, onClick }: { bp: VisibleBP; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="bg-bg-elev rounded-xl shadow-sm border border-border hover:shadow-md hover:border-accent-muted transition-all p-4 text-left group"
    >
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-semibold text-ink truncate group-hover:text-accent-text transition-colors">
            {bp.title}
          </h3>
          <div className="text-xs text-ink-muted truncate mt-0.5">
            {bp.entrepreneur_name}
            {bp.company && <> · {bp.company}</>}
          </div>
        </div>
        <ArrowRight className="w-4 h-4 text-ink-faint group-hover:text-accent-text shrink-0 mt-1 transition-colors" />
      </div>
      <div className="flex items-center gap-2 text-[11px] text-ink-muted mt-2">
        <VisibilityBadge tier={bp.visibility} />
        {bp.industry && <span className="pill pill-neutral">{bp.industry}</span>}
        {bp.updated_at && (
          <span className="ml-auto flex items-center gap-1 text-ink-faint">
            <Clock className="w-3 h-3" />
            {new Date(bp.updated_at).toLocaleDateString()}
          </span>
        )}
      </div>
    </button>
  );
}

// Visibility tiers use the shared .pill-* recipes so they carry the same
// tinted hairline as every other chip and stay legible on any surface.
function VisibilityBadge({ tier }: { tier: string }) {
  if (tier === 'public') {
    return (
      <span className="pill pill-public">
        <Globe2 className="w-3 h-3" /> Public
      </span>
    );
  }
  return (
    <span className="pill pill-followship">
      <UsersRound className="w-3 h-3" /> Followship
    </span>
  );
}

function FollowStatusBadge({
  status,
  source,
}: {
  status: 'pending' | 'active' | 'denied';
  source: string | null;
}) {
  const sourceLabel =
    source === 'entrepreneur_invite' ? '· invited' : '· requested';
  const tone =
    status === 'active'
      ? 'pill-success'
      : status === 'pending'
        ? 'pill-warn'
        : 'pill-neutral';
  return (
    <span className={`pill ${tone}`}>
      {status} {sourceLabel}
    </span>
  );
}

function EmptyState({
  icon,
  title,
  body,
}: {
  icon: React.ReactNode;
  title: string;
  body: string;
}) {
  // Same editorial voice as the entrepreneur workspace's empty states —
  // the one place a human register reads as warmth rather than decoration.
  return (
    <div className="bg-bg-elev border border-dashed border-border-strong rounded-xl p-12 text-center">
      <div className="mx-auto mb-4 flex justify-center opacity-70">{icon}</div>
      <p
        className="font-serif-italic text-ink-subtle"
        style={{ fontSize: 20, margin: 0, marginBottom: 6 }}
      >
        {title}
      </p>
      <p
        className="text-ink-faint mx-auto"
        style={{ fontSize: 13, maxWidth: 420, lineHeight: 1.55 }}
      >
        {body}
      </p>
    </div>
  );
}
