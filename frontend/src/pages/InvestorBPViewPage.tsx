/**
 * InvestorBPViewPage — read-only BP for investors.
 *
 * Visibility-gated by `getVisibleBP` on the backend (returns 403 when the
 * BP is private or the investor lacks an active follow on a followship BP).
 *
 * No edit affordances — no card menus, no "add card", no "delete tab".
 * Chat sidebar with the investor agent is wired in P4.
 */

import { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { CopilotChat } from '@copilotkit/react-ui';
import {
  ArrowLeft,
  FileText,
  Lock,
  Loader2,
  AlertTriangle,
  Globe2,
  UsersRound,
  Building2,
  Lightbulb,
  TrendingUp,
  Briefcase,
  Rocket,
  Users as UsersIcon,
  DollarSign,
  Target,
  PanelRightClose,
  PanelRightOpen,
  Sparkles,
} from 'lucide-react';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import { stripDupeHeading } from '../components/CardItem';
import { TransformPanel } from '../components/TransformPanel';
import { SuggestionChips, welcomeFor } from '../components/AgentChatHelpers';
import { ChatHeader } from '../components/ChatHeader';
import { getVisibleBP } from '../services/investorApi';
import type { BusinessPlan, Tab as BPTab } from '../services/api';
import { useAuth } from '../contexts/AuthContext';

const iconMap: Record<string, React.ElementType> = {
  FileText,
  Lightbulb,
  TrendingUp,
  Briefcase,
  Rocket,
  Users: UsersIcon,
  DollarSign,
  Target,
};

interface ViewBP extends BusinessPlan {
  visibility?: 'private' | 'followship' | 'public';
  entrepreneur_id?: string;
  entrepreneur_name?: string;
  company?: string;
}

export function InvestorBPViewPage() {
  const { investorId, bpId } = useParams<{
    investorId: string;
    bpId: string;
  }>();
  const navigate = useNavigate();
  const { user } = useAuth();

  // Smart back: prefer browser history (so coming from search returns to
  // search, from profile returns to profile, etc). Fall back to a
  // role-aware home for users who landed via a deep link with no
  // history. Admin → /admin (avoid the loader trap); investor →
  // /investor/{id}.
  const fallbackPath =
    user?.role === 'admin' ? '/admin' : `/investor/${investorId}`;
  const goBack = () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate(fallbackPath);
  };

  const [bp, setBp] = useState<ViewBP | null>(null);
  const [activeSlug, setActiveSlug] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ status: number; message: string } | null>(
    null,
  );
  const [chatCollapsed, setChatCollapsed] = useState(false);
  const [transformOpen, setTransformOpen] = useState(false);
  // Stale-fetch guard: each effect run flips its own `alive` flag off
  // on cleanup. State updates from a stale fetch (e.g. user switched
  // BPs while the previous fetch was in flight) are dropped — prevents
  // the "old data overwrites fresh data" race.
  useEffect(() => {
    if (!investorId || !bpId) return;
    let alive = true;
    setLoading(true);
    setError(null);
    (async () => {
      try {
        const data = await getVisibleBP(investorId, bpId);
        if (!alive) return;
        setBp(data);
        const firstSlug = data?.tabs?.[0]?.slug;
        if (firstSlug) setActiveSlug(firstSlug);
      } catch (err: unknown) {
        if (!alive) return;
        const e = err as {
          response?: { status?: number; data?: { detail?: string } };
          message?: string;
        };
        const stat = e.response?.status ?? 0;
        const msg = e.response?.data?.detail || e.message || 'Failed to load BP';
        setError({ status: stat, message: msg });
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [investorId, bpId]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-accent" />
      </div>
    );
  }

  if (error) {
    return (
      <ErrorState
        status={error.status}
        message={error.message}
        onBack={() => goBack()}
      />
    );
  }

  if (!bp) return null;

  const activeTab = bp.tabs?.find((t) => t.slug === activeSlug);

  // h-screen + overflow-hidden, NOT min-h-screen: the document itself must
  // never scroll. With min-h-screen the page grew past the viewport and the
  // whole thing scrolled as one, which pushed the chat composer to the bottom
  // of the DOCUMENT instead of pinning it to the viewport. Each column now
  // owns its own scroll, matching the entrepreneur workspace.
  return (
    <div className="h-screen bg-bg-canvas flex flex-col overflow-hidden">
      {/* Slim Linear-style chrome */}
      <header
        className="bg-bg-subtle border-b border-border flex items-center z-10"
        style={{ height: 52, paddingInline: 16, gap: 10, flexShrink: 0 }}
      >
        <button
          onClick={() => goBack()}
          className="inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors shrink-0"
          style={{ width: 28, height: 28 }}
          title="Back to feed"
          aria-label="Back to feed"
        >
          <ArrowLeft className="w-4 h-4" />
        </button>
        <div className="min-w-0 flex-1 flex items-baseline gap-2">
          <span
            className="text-ink-muted truncate flex items-center gap-1.5"
            style={{ fontSize: 11 }}
          >
            <Building2 className="w-3 h-3" />
            {bp.entrepreneur_name}
            {bp.company && <span>· {bp.company}</span>}
          </span>
          <span className="text-ink-faint" style={{ fontSize: 11 }}>
            /
          </span>
          <span
            className="text-ink truncate"
            style={{ fontSize: 14, fontWeight: 600, letterSpacing: '-0.005em' }}
          >
            {bp.title}
          </span>
        </div>
        <VisibilityPill tier={bp.visibility} />
        <ReadOnlyPill />

        {/* Transform — opens the picker modal (built-in OR storage docs) */}
        <button
          onClick={() => setTransformOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-sm bg-accent text-white hover:bg-accent-hover transition-colors"
          style={{ height: 28, padding: '0 10px', fontSize: 12, fontWeight: 500 }}
        >
          <Sparkles className="w-3 h-3" />
          Transform
        </button>

        <button
          onClick={() => setChatCollapsed((c) => !c)}
          className="inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors shrink-0"
          style={{ width: 28, height: 28 }}
          title={chatCollapsed ? 'Open assistant' : 'Hide assistant'}
        >
          {chatCollapsed ? (
            <PanelRightOpen className="w-4 h-4" />
          ) : (
            <PanelRightClose className="w-4 h-4" />
          )}
        </button>
      </header>

      {/* min-h-0 lets the flex children actually shrink below their content
          height — without it `overflow-y-auto` on a child never engages. */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
        {/* Tabs sidebar */}
        <aside className="w-56 lg:w-64 bg-bg-subtle border-r border-border overflow-y-auto shrink-0 thin-scroll">
          <div className="p-4">
            <h2
              className="tracking-widest-em text-ink-faint mb-3"
              style={{ fontSize: 10, fontWeight: 600 }}
            >
              Sections
            </h2>
            <nav className="space-y-0.5">
              {bp.tabs?.map((tab: BPTab) => {
                const Icon = iconMap[tab.icon || 'FileText'] || FileText;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setActiveSlug(tab.slug)}
                    className={`relative w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-left transition-colors ${
                      activeSlug === tab.slug
                        ? 'bg-accent-soft text-accent-text before:absolute before:left-0 before:top-1.5 before:bottom-1.5 before:w-[2px] before:rounded-full before:bg-accent'
                        : 'text-ink-muted hover:bg-bg-muted'
                    }`}
                  >
                    <Icon className="w-4 h-4 shrink-0" />
                    <span className="text-[13px] font-medium truncate">{tab.name}</span>
                    {tab.cards?.length > 0 && (
                      <span className="ml-auto font-mono tabular-nums text-ink-faint" style={{ fontSize: 11 }}>
                        {tab.cards.length}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>
          </div>
        </aside>

        {/* Tab content */}
        <main className="flex-1 min-w-0 overflow-y-auto thin-scroll">
          <div className="max-w-5xl mx-auto px-6 py-7">
            {/* Matches the entrepreneur workspace's section header so the two
                sides of the product read as one app. */}
            <header className="mb-6">
              <div
                className="tracking-widest-em text-ink-faint"
                style={{ fontSize: 10, marginBottom: 6 }}
              >
                {bp?.title ?? 'Business plan'}
              </div>
              <h2 className="hero-display text-ink" style={{ fontSize: 32, margin: 0 }}>
                {activeTab?.name || 'Select a section'}
              </h2>
              <div className="flex items-center gap-2" style={{ marginTop: 10 }}>
                <span className="accent-bar" />
                <span className="text-ink-faint" style={{ fontSize: 11 }}>
                  {activeTab?.cards?.length
                    ? `${activeTab.cards.length} card${activeTab.cards.length === 1 ? '' : 's'}`
                    : 'Empty section'}
                </span>
              </div>
            </header>

            {activeTab?.cards && activeTab.cards.length > 0 ? (
              <div className="grid grid-cols-6 gap-6">
                {activeTab.cards.map((card) => {
                  const colSpan =
                    card.layout === 'third'
                      ? 'col-span-6 md:col-span-2'
                      : card.layout === 'half'
                        ? 'col-span-6 md:col-span-3'
                        : 'col-span-6';
                  return (
                    <div key={card.id} className={colSpan}>
                      <article className="bg-bg-elev rounded-xl shadow-sm border border-border p-6">
                        {/* Same eyebrow treatment as the entrepreneur side:
                            the card title is metadata, the markdown owns the
                            hierarchy — otherwise the heading renders twice. */}
                        <h3 className="tracking-widest-em text-[10px] font-semibold text-ink-faint mb-4 pb-2 border-b border-border">
                          {card.title}
                        </h3>
                        {card.content_md ? (
                          <MarkdownRenderer
                            content={stripDupeHeading(card.title, card.content_md)}
                            className={
                              card.layout === 'full' || !card.layout
                                ? 'markdown-measure'
                                : ''
                            }
                          />
                        ) : (
                          <p className="text-sm text-ink-faint italic">
                            (no content)
                          </p>
                        )}
                      </article>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="bg-bg-elev rounded-xl shadow-sm border border-border p-12 text-center">
                <FileText className="w-12 h-12 text-ink-faint mx-auto mb-4" />
                <h3 className="text-lg font-medium text-ink mb-2">
                  No content yet
                </h3>
                <p className="text-ink-muted">
                  The entrepreneur hasn't filled in this section.
                </p>
              </div>
            )}
          </div>
        </main>

        {/* Investor agent chat sidebar */}
        {!chatCollapsed && (
          <aside className="w-96 shrink-0 min-h-0 border-l border-border bg-bg-subtle flex flex-col">
            <ChatHeader
              context="RESEARCH"
              primary={bp.title}
              actions={
                <span
                  className="inline-flex items-center text-accent-text bg-accent-soft rounded-full font-semibold"
                  style={{
                    padding: '0 6px',
                    height: 16,
                    fontSize: 9,
                    letterSpacing: '0.04em',
                  }}
                >
                  BETA
                </span>
              }
            />
            <div className="flex-1 min-h-0 overflow-hidden">
              <SuggestionChips
                context={{
                  kind: 'investor-bp',
                  bpTitle: bp.title,
                  entrepreneurName: bp.entrepreneur_name,
                }}
              />
              <CopilotChat
                key={`investor-chat-${bpId}`}
                labels={{
                  initial: welcomeFor({
                    kind: 'investor-bp',
                    bpTitle: bp.title,
                    entrepreneurName: bp.entrepreneur_name,
                  }),
                }}
                className="h-full"
              />
            </div>
          </aside>
        )}
      </div>

      {/* Transform modal — picker for built-in or storage docs */}
      {investorId && bpId && (
        <TransformPanel
          investorId={investorId}
          bpId={bpId}
          bpTitle={bp.title}
          open={transformOpen}
          onClose={() => setTransformOpen(false)}
        />
      )}
    </div>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function VisibilityPill({
  tier,
}: {
  tier?: 'private' | 'followship' | 'public';
}) {
  if (tier === 'public') {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-viz-public-soft text-viz-public px-2 py-1 rounded-full">
        <Globe2 className="w-3 h-3" /> Public
      </span>
    );
  }
  if (tier === 'followship') {
    return (
      <span className="inline-flex items-center gap-1 text-xs bg-viz-followship-soft text-viz-followship px-2 py-1 rounded-full">
        <UsersRound className="w-3 h-3" /> Followship
      </span>
    );
  }
  return null;
}

function ReadOnlyPill() {
  return (
    <span className="pill pill-neutral">
      <Lock className="w-3 h-3" /> Read-only
    </span>
  );
}

function ErrorState({
  status,
  message,
  onBack,
}: {
  status: number;
  message: string;
  onBack: () => void;
}) {
  const denied = status === 403;
  const notFound = status === 404;
  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-8 bg-bg-canvas">
      <div className="max-w-md text-center">
        {denied ? (
          <Lock className="w-12 h-12 text-warn mx-auto mb-4" />
        ) : notFound ? (
          <FileText className="w-12 h-12 text-ink-faint mx-auto mb-4" />
        ) : (
          <AlertTriangle className="w-12 h-12 text-danger mx-auto mb-4" />
        )}
        <h1 className="text-xl font-semibold text-ink mb-2">
          {denied
            ? 'Access required'
            : notFound
              ? 'Business plan not found'
              : 'Something went wrong'}
        </h1>
        <p className="text-sm text-ink-muted mb-6">{message}</p>
        <div className="flex items-center justify-center gap-3">
          <button
            onClick={onBack}
            className="px-4 py-2 border border-border-strong rounded-lg text-sm text-ink hover:bg-bg-muted"
          >
            Back to feed
          </button>
        </div>
      </div>
    </div>
  );
}

