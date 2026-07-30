/**
 * AdminDashboardPage — read-everything view at /admin.
 *
 * Tabs: Stats / Users / Entrepreneurs / Investors / BPs / Artefacts.
 * Each renders a paginated table. No moderation actions in v1.
 */

import { useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Loader2,
  Users,
  Building2,
  User,
  FileText,
  ShieldCheck,
  BarChart3,
  Sparkles,
  ArrowRight,
  Tag as TagIcon,
  Play,
  GitMerge,
  GitBranch,
  Check,
  X,
  ChevronRight,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import {
  adminStats,
  adminListUsers,
  adminListEntrepreneurs,
  adminListInvestors,
  adminListBPs,
  adminListArtefacts,
  adminListPendingTags,
  adminListMasterVocab,
  adminListTagDecisions,
  adminRunTagAgent,
  ADMIN_PAGE_SIZE,
  type PendingTag,
  type MasterTag,
  type TagDecision,
} from '../services/api';
import { AppBar } from '../components/AppBar';
import { toast } from '../components/Toast';

type Tab = 'stats' | 'users' | 'entrepreneurs' | 'investors' | 'bps' | 'artefacts' | 'tags';

interface Stats {
  user_count?: number;
  entrepreneur_count?: number;
  investor_count?: number;
  bp_count?: number;
  public_bps?: number;
  followship_bps?: number;
  private_bps?: number;
  follow_edges?: number;
  artefact_count?: number;
}

export function AdminDashboardPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>('stats');
  const [stats, setStats] = useState<Stats | null>(null);
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);

  const listFn = {
    users: adminListUsers,
    entrepreneurs: adminListEntrepreneurs,
    investors: adminListInvestors,
    bps: adminListBPs,
    artefacts: adminListArtefacts,
  }[tab as Exclude<Tab, 'stats' | 'tags'>];

  // Per-effect alive flag — when the user clicks tabs faster than the
  // network responds, we don't want fetch-A's late response to clobber
  // fetch-B's data. The flag also prevents the loader from getting
  // stuck if the previous fetch finishes after the next one started.
  useEffect(() => {
    let alive = true;
    setLoading(true);
    (async () => {
      try {
        if (tab === 'stats') {
          const s = (await adminStats()) as Stats;
          if (!alive) return;
          setStats(s);
          setRows([]);
          setHasMore(false);
        } else if (tab === 'tags') {
          // handled in TagsPanel — it loads its own state
          if (!alive) return;
          setRows([]);
          setHasMore(false);
        } else {
          const data = await listFn({ limit: ADMIN_PAGE_SIZE, offset: 0 });
          if (!alive) return;
          setRows(data as Record<string, unknown>[]);
          setHasMore(data.length === ADMIN_PAGE_SIZE);
        }
      } catch (err) {
        if (!alive) return;
        console.error(`load ${tab} failed:`, err);
        toast.error(`Could not load ${tab}`);
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  const loadMore = async () => {
    if (loadingMore || tab === 'stats' || tab === 'tags') return;
    setLoadingMore(true);
    try {
      const data = await listFn({ limit: ADMIN_PAGE_SIZE, offset: rows.length });
      setRows((prev) => [...prev, ...(data as Record<string, unknown>[])]);
      setHasMore(data.length === ADMIN_PAGE_SIZE);
    } catch (err) {
      console.error(`load more ${tab} failed:`, err);
      toast.error(`Could not load more ${tab}`);
    } finally {
      setLoadingMore(false);
    }
  };

  if (!user || user.role !== 'admin') {
    return (
      <div className="min-h-screen flex items-center justify-center text-ink-subtle">
        Admins only.
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg-subtle thin-scroll">
      <AppBar
        right={
          <span
            className="font-mono text-warn bg-warn-soft inline-flex items-center gap-1.5 rounded-sm border border-warn/20"
            style={{
              padding: '3px 8px',
              fontSize: 10,
              letterSpacing: '0.08em',
              textTransform: 'uppercase',
            }}
          >
            <ShieldCheck className="w-3 h-3" /> ADMIN MODE
          </span>
        }
      />

      {/* Editorial admin strip */}
      <section
        className="bg-bg border-b border-border"
        style={{ paddingBlock: 28 }}
      >
        <div className="mx-auto" style={{ maxWidth: 1080, paddingInline: 32 }}>
          <div
            className="font-mono tracking-widest-em text-warn"
            style={{ fontSize: 10, marginBottom: 8 }}
          >
            ADMIN · GOD-MODE READ
          </div>
          <h1 className="hero-display" style={{ fontSize: 32, margin: 0 }}>
            Platform dashboard
          </h1>
          <p className="text-ink-muted m-0" style={{ fontSize: 13, marginTop: 6 }}>
            Read-only view across users, entrepreneurs, investors, BPs, and
            artefacts. No moderation actions in v1.
          </p>
        </div>
      </section>

      <main
        className="mx-auto"
        style={{ maxWidth: 1080, paddingInline: 32, paddingBlock: 28 }}
      >
        {/* Tabs */}
        <div className="bg-bg-elev rounded-xl border overflow-x-auto mb-4">
          <div className="flex items-center border-b min-w-fit">
            <Tb active={tab === 'stats'} onClick={() => setTab('stats')} icon={<BarChart3 className="w-4 h-4" />}>
              Stats
            </Tb>
            <Tb active={tab === 'users'} onClick={() => setTab('users')} icon={<Users className="w-4 h-4" />}>
              Users
            </Tb>
            <Tb active={tab === 'entrepreneurs'} onClick={() => setTab('entrepreneurs')} icon={<User className="w-4 h-4" />}>
              Entrepreneurs
            </Tb>
            <Tb active={tab === 'investors'} onClick={() => setTab('investors')} icon={<Building2 className="w-4 h-4" />}>
              Investors
            </Tb>
            <Tb active={tab === 'bps'} onClick={() => setTab('bps')} icon={<FileText className="w-4 h-4" />}>
              BPs
            </Tb>
            <Tb active={tab === 'artefacts'} onClick={() => setTab('artefacts')} icon={<Sparkles className="w-4 h-4" />}>
              Artefacts
            </Tb>
            <Tb active={tab === 'tags'} onClick={() => setTab('tags')} icon={<TagIcon className="w-4 h-4" />}>
              Tags
            </Tb>
          </div>
        </div>

        {loading && (
          <div className="flex items-center gap-2 text-sm text-ink-subtle py-4">
            <Loader2 className="w-4 h-4 animate-spin" /> Loading…
          </div>
        )}

        {!loading && tab === 'stats' && stats && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Stat label="Users" value={stats.user_count ?? 0} />
            <Stat label="Entrepreneurs" value={stats.entrepreneur_count ?? 0} />
            <Stat label="Investors" value={stats.investor_count ?? 0} />
            <Stat label="BPs" value={stats.bp_count ?? 0} />
            <Stat label="Public BPs" value={stats.public_bps ?? 0} tone="emerald" />
            <Stat label="Followship BPs" value={stats.followship_bps ?? 0} tone="blue" />
            <Stat label="Private BPs" value={stats.private_bps ?? 0} tone="gray" />
            <Stat label="Follow edges" value={stats.follow_edges ?? 0} tone="amber" />
            <Stat label="Artefacts" value={stats.artefact_count ?? 0} tone="emerald" />
          </div>
        )}

        {!loading && tab === 'tags' && <TagsPanel />}

        {!loading && tab !== 'stats' && tab !== 'tags' && (
          <>
            <DataTable rows={rows} tab={tab} onOpenEnt={(id) => navigate(`/entrepreneurs/${id}`)} onOpenBP={(eid, bpId) => navigate(`/workspace/${eid}/${bpId}`)} />
            {hasMore && (
              <div className="flex justify-center mt-4">
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="inline-flex items-center gap-2 rounded-md bg-bg-elev border hover:bg-bg-subtle disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                  style={{ height: 32, padding: '0 14px', fontSize: 12, fontWeight: 500 }}
                >
                  {loadingMore && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {loadingMore ? 'Loading…' : `Load more (${rows.length} loaded)`}
                </button>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

// ─── Tags governance panel ───────────────────────────────────────

function TagsPanel() {
  const [pending, setPending] = useState<PendingTag[]>([]);
  const [master, setMaster] = useState<Record<string, MasterTag[]>>({});
  const [decisions, setDecisions] = useState<TagDecision[]>([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [p, m, d] = await Promise.all([
        adminListPendingTags(50),
        adminListMasterVocab(),
        adminListTagDecisions(50),
      ]);
      setPending(p);
      setMaster(m);
      setDecisions(d);
    } catch (err) {
      console.error('load tag panel failed:', err);
      toast.error('Could not load tag governance data');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const runAgent = async () => {
    if (running) return;
    setRunning(true);
    try {
      const res = await adminRunTagAgent(10);
      const n = res.decisions?.length ?? 0;
      toast.success(
        n > 0
          ? `Admin agent made ${n} decision${n === 1 ? '' : 's'}`
          : 'Admin agent ran — no pending tags to review',
      );
      await load();
    } catch (err) {
      console.error('run admin agent failed:', err);
      toast.error('Admin agent run failed');
    } finally {
      setRunning(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-ink-subtle py-4">
        <Loader2 className="w-4 h-4 animate-spin" /> Loading tag governance…
      </div>
    );
  }

  const masterCount = Object.values(master).reduce((s, arr) => s + arr.length, 0);

  return (
    <div className="space-y-4">
      {/* Controls strip */}
      <div className="bg-bg-elev border rounded-xl p-4 flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-5 text-xs text-ink-muted">
          <Metric label="Pending" value={pending.length} tone={pending.length > 0 ? 'warn' : 'neutral'} />
          <Metric label="Master vocab" value={masterCount} tone="neutral" />
          <Metric label="Decisions logged" value={decisions.length} tone="neutral" />
        </div>
        <button
          onClick={runAgent}
          disabled={running}
          className="inline-flex items-center gap-2 rounded-md bg-accent text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          style={{ height: 32, padding: '0 12px', fontSize: 12, fontWeight: 500 }}
        >
          {running ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Play className="w-3.5 h-3.5" />
          )}
          {running ? 'Running…' : 'Run admin agent'}
        </button>
      </div>

      {/* Pending tags */}
      <Section
        title="Pending tags"
        subtitle={pending.length === 0 ? 'No pending proposals' : `${pending.length} awaiting review`}
        icon={<Sparkles className="w-3.5 h-3.5" />}
      >
        {pending.length === 0 ? (
          <EmptyHint>Entrepreneur agents propose new tags here when content doesn't match the master vocabulary.</EmptyHint>
        ) : (
          <ul className="divide-y">
            {pending.map((t) => (
              <li key={t.id} className="px-4 py-3 flex items-start gap-3">
                <span className="pill pill-warn shrink-0" style={{ marginTop: 2 }}>
                  {t.namespace}:{t.value}
                </span>
                <div className="min-w-0 flex-1">
                  {t.definition && (
                    <p className="text-ink text-sm m-0 leading-snug">{t.definition}</p>
                  )}
                  <div className="flex items-center gap-3 mt-1 text-[11px] text-ink-faint">
                    <span>used {t.usage_count}×</span>
                    {t.proposed_source && <span>· from {t.proposed_source}</span>}
                    {t.created_at && <span>· {fmtDate(t.created_at)}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>

      {/* Master vocab tree */}
      <Section
        title="Master vocabulary"
        subtitle={`${masterCount} approved tags across ${Object.keys(master).length} namespace${Object.keys(master).length === 1 ? '' : 's'}`}
        icon={<GitBranch className="w-3.5 h-3.5" />}
      >
        {masterCount === 0 ? (
          <EmptyHint>Master vocabulary is empty.</EmptyHint>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-px bg-border">
            {Object.entries(master)
              .sort(([a], [b]) => a.localeCompare(b))
              .map(([ns, tags]) => (
                <div key={ns} className="bg-bg-elev p-4">
                  <div className="font-mono tracking-widest-em text-ink-muted mb-2" style={{ fontSize: 9.5 }}>
                    {ns}
                    <span className="text-ink-faint ml-2">{tags.length}</span>
                  </div>
                  <NamespaceTree tags={tags} />
                </div>
              ))}
          </div>
        )}
      </Section>

      {/* Decision log */}
      <Section
        title="Decision log"
        subtitle={decisions.length === 0 ? 'No decisions yet' : `${decisions.length} most recent`}
        icon={<GitMerge className="w-3.5 h-3.5" />}
      >
        {decisions.length === 0 ? (
          <EmptyHint>The admin agent's decisions will appear here once it runs.</EmptyHint>
        ) : (
          <ul className="divide-y">
            {decisions.map((d) => (
              <li key={d.id} className="px-4 py-3 flex items-start gap-3">
                <ActionPill action={d.action} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-ink" style={{ fontSize: 11.5 }}>
                      {d.namespace}:{d.value}
                    </span>
                    {d.target_value && (
                      <>
                        <ChevronRight className="w-3 h-3 text-ink-faint" />
                        <span className="font-mono text-ink-muted" style={{ fontSize: 11.5 }}>
                          {d.target_value}
                        </span>
                      </>
                    )}
                  </div>
                  {d.reasoning && (
                    <p className="text-ink-muted text-[12px] m-0 mt-1 leading-snug">{d.reasoning}</p>
                  )}
                  <div className="flex items-center gap-2 mt-1 text-[10px] text-ink-faint">
                    <span>by {d.decided_by}</span>
                    {d.ts && <span>· {fmtDate(d.ts)}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

function Section({
  title,
  subtitle,
  icon,
  children,
}: {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="bg-bg-elev border rounded-xl overflow-hidden">
      <div className="px-4 py-3 border-b flex items-center gap-2">
        <span className="inline-flex items-center justify-center text-ink-muted" style={{ width: 18, height: 18 }}>
          {icon}
        </span>
        <h3 className="text-sm font-medium text-ink m-0">{title}</h3>
        <span className="text-ink-faint text-[11px]">· {subtitle}</span>
      </div>
      {children}
    </div>
  );
}

function NamespaceTree({ tags }: { tags: MasterTag[] }) {
  // Build parent → children map within this namespace.
  const childrenByParent: Record<string, MasterTag[]> = {};
  const roots: MasterTag[] = [];
  const idsInNamespace = new Set(tags.map((t) => t.id));
  tags.forEach((t) => {
    if (t.parent_id && idsInNamespace.has(t.parent_id)) {
      (childrenByParent[t.parent_id] ??= []).push(t);
    } else {
      roots.push(t);
    }
  });

  const renderNode = (t: MasterTag, depth: number) => {
    const kids = childrenByParent[t.id] ?? [];
    return (
      <li key={t.id}>
        <div
          className="flex items-center gap-2 py-1 text-[12px] text-ink"
          style={{ paddingLeft: depth * 12 }}
          title={t.definition ?? undefined}
        >
          {depth > 0 && <span className="text-ink-faint">└</span>}
          <span className="font-mono">{t.value}</span>
          {t.usage > 0 && (
            <span className="text-ink-faint text-[10px]">· {t.usage}</span>
          )}
        </div>
        {kids.length > 0 && (
          <ul className="m-0 list-none p-0">
            {kids.map((k) => renderNode(k, depth + 1))}
          </ul>
        )}
      </li>
    );
  };

  return (
    <ul className="m-0 list-none p-0">
      {roots
        .sort((a, b) => a.value.localeCompare(b.value))
        .map((r) => renderNode(r, 0))}
    </ul>
  );
}

function ActionPill({ action }: { action: string }) {
  const map: Record<string, { tone: string; icon: React.ReactNode; label: string }> = {
    promote: { tone: 'pill-success', icon: <Check className="w-3 h-3" />, label: 'promote' },
    merge: { tone: 'pill-info', icon: <GitMerge className="w-3 h-3" />, label: 'merge' },
    synonym: { tone: 'pill-info', icon: <GitBranch className="w-3 h-3" />, label: 'synonym' },
    reject: { tone: 'pill-danger', icon: <X className="w-3 h-3" />, label: 'reject' },
  };
  const m = map[action] ?? { tone: 'pill-neutral', icon: null, label: action };
  return (
    <span className={`pill ${m.tone} shrink-0`} style={{ marginTop: 2 }}>
      {m.icon}
      {m.label}
    </span>
  );
}

function Metric({ label, value, tone }: { label: string; value: number; tone: 'warn' | 'neutral' }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <span
        className="text-ink font-mono"
        style={{ fontSize: 20, fontWeight: 600, lineHeight: 1, letterSpacing: '-0.02em', color: tone === 'warn' ? 'var(--c-warn)' : undefined }}
      >
        {value}
      </span>
      <span className="text-ink-faint" style={{ fontSize: 11 }}>{label}</span>
    </div>
  );
}

function EmptyHint({ children }: { children: React.ReactNode }) {
  return (
    <div className="px-4 py-6 text-center text-sm text-ink-faint">{children}</div>
  );
}

function fmtDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

function Tb({ active, onClick, icon, children }: { active: boolean; onClick: () => void; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 transition-colors whitespace-nowrap ${
        active ? 'text-warn border-warn bg-warn-soft/50' : 'text-ink-muted border-transparent hover:bg-bg-subtle'
      }`}
    >
      {icon}
      {children}
    </button>
  );
}

function Stat({ label, value, tone = 'primary' }: { label: string; value: number; tone?: 'primary' | 'emerald' | 'blue' | 'amber' | 'gray' }) {
  const colors: Record<string, string> = {
    primary: 'text-ink',
    emerald: 'text-success',
    blue: 'text-info',
    amber: 'text-warn',
    gray: 'text-ink-muted',
  };
  return (
    <div className="bg-bg-elev border rounded-xl p-4">
      <div className="text-xs text-ink-subtle">{label}</div>
      <div className={`text-2xl font-semibold ${colors[tone]}`}>{value}</div>
    </div>
  );
}

function DataTable({
  rows,
  tab,
  onOpenEnt,
  onOpenBP,
}: {
  rows: Record<string, unknown>[];
  tab: Tab;
  onOpenEnt: (id: string) => void;
  onOpenBP: (entId: string, bpId: string) => void;
}) {
  if (rows.length === 0) {
    return (
      <div className="bg-bg-elev border-2 border-dashed border-border rounded-xl p-10 text-center text-sm text-ink-subtle">
        No data.
      </div>
    );
  }

  // Columns per tab
  const cols: Record<Tab, { key: string; label: string; render?: (r: Record<string, unknown>) => React.ReactNode }[]> = {
    stats: [],
    tags: [],
    users: [
      { key: 'email', label: 'Email' },
      { key: 'role', label: 'Role' },
      { key: 'profile_label', label: 'Profile' },
      { key: 'profile_name', label: 'Profile name' },
      { key: 'created_at', label: 'Created' },
    ],
    entrepreneurs: [
      { key: 'name', label: 'Name' },
      { key: 'company', label: 'Company' },
      { key: 'industry', label: 'Industry' },
      { key: 'discoverable', label: 'Discov.' },
      { key: 'bp_count', label: 'BPs' },
      { key: 'public_bp_count', label: 'Pub' },
      { key: 'followship_bp_count', label: 'Follow' },
      { key: 'account_email', label: 'Account' },
      {
        key: '__open',
        label: '',
        render: (r) => (
          <button
            onClick={() => onOpenEnt(String(r.id))}
            className="text-success hover:underline inline-flex items-center gap-1 text-xs"
          >
            Open <ArrowRight className="w-3 h-3" />
          </button>
        ),
      },
    ],
    investors: [
      { key: 'name', label: 'Name' },
      { key: 'firm', label: 'Firm' },
      { key: 'active_follows', label: 'Active' },
      { key: 'pending_follows', label: 'Pending' },
      { key: 'account_email', label: 'Account' },
      { key: 'created_at', label: 'Created' },
    ],
    bps: [
      { key: 'title', label: 'Title' },
      { key: 'visibility', label: 'Tier' },
      { key: 'entrepreneur_name', label: 'Owner' },
      { key: 'company', label: 'Company' },
      { key: 'updated_at', label: 'Updated' },
      {
        key: '__open',
        label: '',
        render: (r) =>
          r.entrepreneur_id && r.id ? (
            <button
              onClick={() => onOpenBP(String(r.entrepreneur_id), String(r.id))}
              className="text-warn hover:underline inline-flex items-center gap-1 text-xs"
            >
              Open <ArrowRight className="w-3 h-3" />
            </button>
          ) : null,
      },
    ],
    artefacts: [
      { key: 'title', label: 'Title' },
      { key: 'template_label', label: 'Template' },
      { key: 'investor_name', label: 'Investor' },
      { key: 'bp_title', label: 'From BP' },
      { key: 'size', label: 'Size' },
      { key: 'created_at', label: 'Created' },
    ],
  };
  const tabCols = cols[tab];

  return (
    <div className="bg-bg-elev border rounded-xl overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="bg-bg-subtle border-b">
          <tr>
            {tabCols.map((c) => (
              <th
                key={c.key}
                className="text-left font-medium text-ink-subtle px-3 py-2 whitespace-nowrap"
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((r, i) => (
            <tr key={i} className="hover:bg-bg-subtle">
              {tabCols.map((c) => (
                <td
                  key={c.key}
                  className="px-3 py-2 align-top whitespace-nowrap text-ink-muted"
                >
                  {c.render
                    ? c.render(r)
                    : formatCell(r[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function formatCell(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? '✓' : '✗';
  if (typeof v === 'number') return v.toLocaleString();
  if (typeof v === 'string') {
    if (v.length > 32) return v.slice(0, 30) + '…';
    return v;
  }
  return String(v);
}
