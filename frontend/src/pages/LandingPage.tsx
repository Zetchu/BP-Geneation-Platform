/**
 * LandingPage — public marketing surface at `/`.
 *
 * Aesthetic: Linear/Vercel — monochrome neutrals + indigo accent.
 * Editorial Instrument Serif italic for the hero highlights.
 *
 * Sections:
 *   1. Eyebrow pill + serif italic hero
 *   2. Inline product preview (workspace-ish frame)
 *   3. Two front doors — persona cards (light + dark)
 *   4. Method — graph SVG + spec list
 *   5. Footer
 */

import { useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  Building2,
  Check,
  Loader2,
  Mail,
  Rocket,
  ShieldCheck,
  Target,
  TrendingUp,
  User,
  Users,
  Wallet,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { MarketingNav } from '../components/MarketingNav';
import { Logo } from '../components/Logo';
import { Sparkline } from '../components/Sparkline';

export function LandingPage() {
  const navigate = useNavigate();
  const { user, loading } = useAuth();

  useEffect(() => {
    if (!loading && user) navigate('/app', { replace: true });
  }, [user, loading, navigate]);

  return (
    <div className="min-h-screen bg-bg text-ink thin-scroll" style={{ overflowX: 'hidden' }}>
      <MarketingNav />

      {/* ─── Hero ────────────────────────────────────────────────── */}
      <section
        className="mx-auto"
        style={{ maxWidth: 1100, padding: '80px 32px 48px', position: 'relative' }}
      >
        {/* Eyebrow pill */}
        <div
          className="inline-flex items-center gap-2 rounded-full border bg-bg-subtle"
          style={{
            padding: '4px 10px 4px 4px',
            fontSize: 11,
            color: 'var(--c-text-muted)',
            borderColor: 'var(--c-border)',
            marginBottom: 28,
          }}
        >
          <span className="pill pill-accent" style={{ padding: '1px 7px', fontSize: 10 }}>
            NEW
          </span>
          Investor agent · audit, summarise, draft a memo from any BP
          <ArrowRight className="w-3 h-3 text-ink-faint" />
        </div>

        <h1
          className="hero-display"
          style={{ fontSize: 76, margin: 0, marginBottom: 20, maxWidth: 920 }}
        >
          Where business plans get
          <br />
          <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
            written
          </span>
          , not just{' '}
          <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
            filed
          </span>
          .
        </h1>

        <p
          className="text-ink-muted"
          style={{ fontSize: 18, maxWidth: 620, margin: 0, marginBottom: 36, lineHeight: 1.5 }}
        >
          Entrepreneurs co-author investor-ready BPs with a deep agent. Investors
          discover, audit and analyse them with their own.{' '}
          <span className="text-ink">One graph. Two front doors. Zero copy-paste.</span>
        </p>

        <div className="flex flex-wrap items-center gap-3" style={{ marginBottom: 56 }}>
          <Link
            to="/signup"
            className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
            style={{ height: 40, padding: '0 16px', fontSize: 14 }}
          >
            Start a business plan
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
          <Link
            to="/for-investors"
            className="inline-flex items-center gap-2 rounded-md bg-bg border border-border-strong hover:bg-bg-subtle transition-colors text-ink"
            style={{ height: 40, padding: '0 16px', fontSize: 14, fontWeight: 500 }}
          >
            I'm an investor
            <ArrowUpRight className="w-3.5 h-3.5" />
          </Link>
          <span className="hidden md:inline text-ink-faint" style={{ fontSize: 12, marginLeft: 12 }}>
            <span className="kbd">⌘</span>{' '}
            <span className="kbd">K</span>{' '}
            open command bar anywhere
          </span>
        </div>

        {/* ─── Inline product preview ───────────────────────────── */}
        <ProductPreview />
      </section>

      {/* ─── Two front doors ──────────────────────────────────── */}
      <section className="mx-auto" style={{ maxWidth: 1100, padding: '64px 32px' }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 28 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            02 — TWO FRONT DOORS
          </span>
        </div>
        <h2
          className="hero-display"
          style={{ fontSize: 44, maxWidth: 720, margin: 0, marginBottom: 32 }}
        >
          One graph. Two agents. One source of truth between them.
        </h2>
        <div className="grid gap-4 md:grid-cols-2">
          <PersonaCard
            tag="For entrepreneurs"
            icon={<User className="w-4 h-4" />}
            title="Co-author the boring parts. Keep the soul."
            bullets={[
              'Deep Agent drafts 8 tabs × N cards with HITL approvals',
              'Data Room: drop PDFs, decks, transcripts — it reads before writing',
              'Investor Pack export: Excel + Word + PDF, formulas wired',
              'Three-tier visibility per BP, teaser-first, you control follows',
            ]}
            cta="Start a plan"
            ctaLink="/signup"
          />
          <PersonaCard
            dark
            tag="For investors"
            icon={<Building2 className="w-4 h-4" />}
            title="Discover signal. Audit faster than you can read."
            bullets={[
              'Hybrid RAG search: NL → tag filter → vector → LLM rerank',
              'Audit, summarise, draft memo — your own deep agent',
              'One-click memo (DOCX) and 10-axis scorecard (XLSX)',
              'Saved searches + artefacts library, scoped to you',
            ]}
            cta="Open the deal flow"
            ctaLink="/for-investors"
          />
        </div>
      </section>

      {/* ─── Method ──────────────────────────────────────────── */}
      <section className="mx-auto" style={{ maxWidth: 1100, padding: '64px 32px 32px' }}>
        <div className="grid items-center gap-14 md:grid-cols-[1fr_1.1fr]">
          <div>
            <div className="flex items-baseline gap-3" style={{ marginBottom: 28 }}>
              <span className="accent-bar" />
              <span
                className="tracking-widest-em text-ink-muted"
                style={{ fontSize: 11 }}
              >
                03 — METHOD
              </span>
            </div>
            <h2 className="hero-display" style={{ fontSize: 40, margin: 0, marginBottom: 16 }}>
              Plans aren't documents. They're{' '}
              <em className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
                graphs
              </em>
              .
            </h2>
            <p
              className="text-ink-muted"
              style={{ fontSize: 15, lineHeight: 1.6, marginBottom: 20 }}
            >
              Every entrepreneur, plan, tab, card, tag and embedding lives in one Neo4j
              graph. That's why the investor side can search{' '}
              <em className="font-serif-italic">across</em> plans by stage, sector, raise
              size — and ground every answer back to the card it came from.
            </p>
            <div className="flex flex-col gap-2.5">
              <Spec k="Storage" v="Neo4j 5.13+ · native vector index" />
              <Spec k="Embeddings" v="all-MiniLM-L6-v2 · 384-dim · cosine" />
              <Spec k="Brain" v="Kimi K2.5 via Moonshot · tool-calling" />
              <Spec k="Surface" v="CopilotKit AG-UI · streaming HITL" />
            </div>
          </div>
          <GraphDiagram />
        </div>
      </section>

      {/* ─── Footer ──────────────────────────────────────────── */}
      <footer
        className="mx-auto flex items-center justify-between border-t border-border"
        style={{
          maxWidth: 1100,
          padding: '40px 32px',
          marginTop: 64,
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Logo />
          <span className="text-ink-faint" style={{ fontSize: 11 }}>
            Built with Deep Agents · Kimi K2.5 · Neo4j
          </span>
        </div>
        <div
          className="hidden sm:flex gap-6 text-ink-muted"
          style={{ fontSize: 12 }}
        >
          <a className="hover:text-ink cursor-default">Privacy</a>
          <a className="hover:text-ink cursor-default">Security</a>
          <a className="hover:text-ink cursor-default">Terms</a>
          <a className="hover:text-ink cursor-default">Status</a>
        </div>
      </footer>
    </div>
  );
}

// ─── Hero product preview ──────────────────────────────────────────────

function ProductPreview() {
  return (
    <div
      className="overflow-hidden bg-bg shadow-lg"
      style={{
        border: '1px solid var(--c-border)',
        borderRadius: 16,
      }}
    >
      {/* Mac-style chrome */}
      <div
        className="flex items-center gap-2 border-b border-border bg-bg-subtle"
        style={{ height: 36, padding: '0 12px' }}
      >
        <div className="flex gap-1.5">
          <span className="w-2.5 h-2.5 rounded-full" style={{ background: '#fca5a5' }} />
          <span className="w-2.5 h-2.5 rounded-full" style={{ background: '#fcd34d' }} />
          <span className="w-2.5 h-2.5 rounded-full" style={{ background: '#86efac' }} />
        </div>
        <span
          className="ml-4 font-mono text-ink-faint"
          style={{ fontSize: 11 }}
        >
          studio.bp / lumen-ai / financials
        </span>
        <div className="ml-auto hidden sm:flex gap-1.5">
          <span className="pill pill-followship" style={{ fontSize: 10 }}>
            <Users className="w-2.5 h-2.5" /> 7 followers
          </span>
          <span className="pill pill-success" style={{ fontSize: 10 }}>
            <Check className="w-2.5 h-2.5" /> draft 3 ready
          </span>
        </div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: '180px 1fr 280px', minHeight: 320 }}>
        {/* Sidebar */}
        <div className="border-r border-border" style={{ padding: 12 }}>
          <div
            className="tracking-widest-em text-ink-faint"
            style={{ fontSize: 9, marginBottom: 8, paddingLeft: 8 }}
          >
            SECTIONS
          </div>
          {[
            ['Cover', false, 1],
            ['Problem', false, 2],
            ['Solution', false, 3],
            ['Market', false, 4],
            ['Financials', true, 4],
            ['Team', false, 2],
            ['Ask', false, 3],
            ['Appendix', false, 1],
          ].map(([n, active, count], i) => (
            <div
              key={i}
              className="flex items-center gap-2 rounded-md"
              style={{
                padding: '6px 8px',
                background: active ? 'var(--c-bg-muted)' : 'transparent',
                fontWeight: active ? 500 : 400,
                fontSize: 12,
                color: active ? 'var(--c-text)' : 'var(--c-text-muted)',
                marginBottom: 1,
              }}
            >
              {n as string}
              <span
                className="ml-auto text-ink-faint"
                style={{ fontSize: 10 }}
              >
                {count as number}
              </span>
            </div>
          ))}
        </div>

        {/* Center */}
        <div className="bg-bg-subtle" style={{ padding: 24 }}>
          <div className="flex items-baseline gap-3" style={{ marginBottom: 16 }}>
            <h3
              className="font-serif"
              style={{ fontSize: 28, margin: 0, letterSpacing: '-0.02em' }}
            >
              Financials
            </h3>
            <span className="pill pill-warn">
              <Loader2 className="w-2.5 h-2.5 animate-spin" /> agent revising
            </span>
          </div>
          <div className="grid gap-3" style={{ gridTemplateColumns: '1fr 1fr' }}>
            <div
              className="bg-bg border border-border"
              style={{ padding: 14, borderRadius: 12 }}
            >
              <div
                className="text-ink-faint"
                style={{ fontSize: 11, marginBottom: 6 }}
              >
                ARR projection · Y3
              </div>
              <div
                className="font-serif"
                style={{ fontSize: 26, lineHeight: 1, marginBottom: 10 }}
              >
                $8.4
                <span
                  className="text-ink-muted"
                  style={{ fontSize: 14 }}
                >
                  M
                </span>
              </div>
              <Sparkline data={[1, 2, 2, 3, 4, 5, 6, 8, 10, 12, 14, 17]} width={170} height={32} />
            </div>
            <div
              className="bg-bg border border-border"
              style={{ padding: 14, borderRadius: 12 }}
            >
              <div className="text-ink-faint" style={{ fontSize: 11, marginBottom: 6 }}>
                Runway · current
              </div>
              <div
                className="font-serif"
                style={{ fontSize: 26, lineHeight: 1, marginBottom: 10 }}
              >
                14{' '}
                <span className="text-ink-muted" style={{ fontSize: 14 }}>
                  months
                </span>
              </div>
              <div
                className="bg-bg-muted rounded-sm overflow-hidden"
                style={{ height: 4 }}
              >
                <div className="bg-accent" style={{ width: '62%', height: '100%' }} />
              </div>
              <div className="text-ink-faint" style={{ fontSize: 10, marginTop: 6 }}>
                $1.4M ARR · burn $94k/mo
              </div>
            </div>
          </div>
          <div
            className="bg-bg border border-border"
            style={{ padding: 14, marginTop: 12, borderRadius: 12 }}
          >
            <div
              className="tracking-widest-em text-ink-faint"
              style={{ fontSize: 10, marginBottom: 8 }}
            >
              UNIT ECONOMICS · COHORT 24Q3
            </div>
            <div className="flex gap-6 flex-wrap" style={{ fontSize: 13 }}>
              <Metric k="CAC" v="$1,240" delta="+4%" />
              <Metric k="LTV" v="$11,800" delta="+12%" pos />
              <Metric k="Payback" v="9.4 mo" delta="−2.1" pos />
              <Metric k="Gross margin" v="78%" delta="+3pp" pos />
            </div>
          </div>
        </div>

        {/* Co-author panel */}
        <div
          className="border-l border-border flex flex-col gap-2"
          style={{ padding: 12 }}
        >
          <div
            className="flex items-center gap-1.5 text-ink-muted"
            style={{ fontSize: 11 }}
          >
            <span
              className="inline-block rounded-full bg-accent"
              style={{ width: 8, height: 8 }}
            />
            Co-author
          </div>
          <div
            className="bg-bg-subtle"
            style={{
              borderRadius: 8,
              padding: 10,
              fontSize: 11.5,
              lineHeight: 1.5,
            }}
          >
            I pulled cohort retention from your data room (notion-export.pdf, p. 14).
            The CAC payback dropped to <b>9.4 mo</b> — want me to redraft the
            unit-economics card?
          </div>
          <div className="flex flex-col gap-1" style={{ marginTop: 4 }}>
            <button
              className="inline-flex items-center justify-start gap-1.5 bg-bg border border-border-strong hover:bg-bg-subtle text-ink rounded-sm"
              style={{
                height: 26,
                padding: '0 8px',
                fontSize: 12,
                fontWeight: 500,
              }}
            >
              <Check className="w-3 h-3" /> Approve & insert
            </button>
            <button
              className="inline-flex items-center justify-start gap-1.5 text-ink-muted hover:text-ink hover:bg-bg-muted rounded-sm"
              style={{ height: 26, padding: '0 8px', fontSize: 12 }}
            >
              Edit first
            </button>
            <button
              className="inline-flex items-center justify-start gap-1.5 text-ink-muted hover:text-ink hover:bg-bg-muted rounded-sm"
              style={{ height: 26, padding: '0 8px', fontSize: 12 }}
            >
              Skip
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ─── helpers ───────────────────────────────────────────────────────────

function Metric({
  k,
  v,
  delta,
  pos,
}: {
  k: string;
  v: string;
  delta: string;
  pos?: boolean;
}) {
  return (
    <div>
      <div
        className="tracking-widest-em text-ink-faint"
        style={{ fontSize: 10, marginBottom: 2 }}
      >
        {k}
      </div>
      <div className="font-medium">{v}</div>
      <div
        style={{
          fontSize: 10,
          color: pos ? 'var(--c-success)' : 'var(--c-text-muted)',
          marginTop: 1,
        }}
      >
        {delta}
      </div>
    </div>
  );
}

function Spec({ k, v }: { k: string; v: string }) {
  return (
    <div
      className="flex items-baseline gap-4 border-b border-dashed border-border"
      style={{ paddingBottom: 8 }}
    >
      <div
        className="tracking-widest-em text-ink-faint"
        style={{ width: 100, fontSize: 11 }}
      >
        {k}
      </div>
      <div className="font-mono text-ink" style={{ fontSize: 12 }}>
        {v}
      </div>
    </div>
  );
}

function PersonaCard({
  tag,
  icon,
  title,
  bullets,
  cta,
  ctaLink,
  dark,
}: {
  tag: string;
  icon: React.ReactNode;
  title: string;
  bullets: string[];
  cta: string;
  ctaLink: string;
  dark?: boolean;
}) {
  return (
    <div
      className="flex flex-col gap-4 relative overflow-hidden"
      style={{
        padding: 28,
        borderRadius: 16,
        background: dark ? 'var(--c-text)' : 'var(--c-bg-subtle)',
        color: dark ? 'var(--c-bg)' : 'var(--c-text)',
        border: '1px solid ' + (dark ? 'var(--c-text)' : 'var(--c-border)'),
        minHeight: 320,
      }}
    >
      <div
        className="inline-flex items-center gap-1.5 rounded-full self-start"
        style={{
          padding: '3px 8px',
          background: dark ? 'rgba(255,255,255,0.08)' : 'var(--c-bg)',
          border: '1px solid ' + (dark ? 'rgba(255,255,255,0.12)' : 'var(--c-border)'),
          fontSize: 11,
          color: dark ? '#d6d3d1' : 'var(--c-text-muted)',
        }}
      >
        {icon}
        {tag}
      </div>
      <h3 className="hero-display" style={{ fontSize: 26, margin: 0, lineHeight: 1.1 }}>
        {title}
      </h3>
      <ul className="m-0 p-0 list-none flex flex-col gap-2">
        {bullets.map((b, i) => (
          <li
            key={i}
            className="flex gap-2.5"
            style={{
              fontSize: 13.5,
              lineHeight: 1.5,
              color: dark ? '#d6d3d1' : 'var(--c-text-muted)',
            }}
          >
            <Check
              className="shrink-0"
              style={{ width: 14, height: 14, marginTop: 3, color: 'var(--c-accent)' }}
            />
            {b}
          </li>
        ))}
      </ul>
      <Link
        to={ctaLink}
        className="inline-flex items-center gap-2 rounded-md font-medium self-start mt-auto transition-opacity hover:opacity-90"
        style={{
          height: 32,
          padding: '0 12px',
          fontSize: 13,
          background: dark ? 'var(--c-accent)' : 'var(--c-text)',
          color: dark ? '#fff' : 'var(--c-bg)',
        }}
      >
        {cta}
        <ArrowRight className="w-3.5 h-3.5" />
      </Link>
    </div>
  );
}

function GraphDiagram() {
  const edges: [number, number, number, number][] = [
    [80, 60, 240, 100],
    [80, 60, 240, 180],
    [240, 100, 380, 60],
    [240, 100, 380, 130],
    [240, 180, 380, 200],
    [240, 180, 380, 260],
    [80, 220, 240, 180],
    [80, 220, 240, 260],
    [240, 260, 380, 260],
  ];
  const nodes: [string, number, number, string, string][] = [
    ['Founder', 80, 60, 'var(--c-bg)', 'var(--c-text)'],
    ['Founder', 80, 220, 'var(--c-bg)', 'var(--c-text)'],
    ['BP · Lumen', 240, 100, 'var(--c-text)', 'var(--c-bg)'],
    ['BP · Helix', 240, 180, 'var(--c-text)', 'var(--c-bg)'],
    ['BP · Forge', 240, 260, 'var(--c-text)', 'var(--c-bg)'],
    ['Tab', 380, 60, 'var(--c-accent-soft)', 'var(--c-accent-text)'],
    ['Card', 380, 130, 'var(--c-accent-soft)', 'var(--c-accent-text)'],
    ['Tag', 380, 200, 'var(--c-accent-soft)', 'var(--c-accent-text)'],
    ['Investor', 380, 260, 'var(--c-bg)', 'var(--c-text)'],
  ];
  return (
    <svg viewBox="0 0 480 320" className="w-full h-auto" aria-hidden>
      <defs>
        <pattern id="g-grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r="0.6" fill="rgba(0,0,0,0.08)" />
        </pattern>
      </defs>
      <rect width="480" height="320" fill="url(#g-grid)" />
      {edges.map(([x1, y1, x2, y2], i) => (
        <line
          key={i}
          x1={x1}
          y1={y1}
          x2={x2}
          y2={y2}
          stroke="var(--c-border-strong)"
          strokeWidth="1"
        />
      ))}
      {nodes.map(([label, x, y, fill, text], i) => (
        <g key={i}>
          <rect
            x={x - 38}
            y={y - 12}
            width="76"
            height="24"
            rx="6"
            fill={fill}
            stroke="var(--c-border-strong)"
            strokeWidth="1"
          />
          <text
            x={x}
            y={y + 4}
            fontSize="10.5"
            fontFamily="Geist Mono, monospace"
            fontWeight="500"
            textAnchor="middle"
            fill={text}
          >
            {label}
          </text>
        </g>
      ))}
      <text
        x="240"
        y="305"
        fontSize="10"
        textAnchor="middle"
        fill="var(--c-text-faint)"
        fontFamily="Geist Mono, monospace"
      >
        :Entrepreneur—[:HAS_BP]→:BusinessPlan—[:HAS_TAB]→:Tab—[:HAS_CARD]→:Card
      </text>
    </svg>
  );
}

// silence unused-imports for icons we kept available for future enhancements
void [Mail, Rocket, ShieldCheck, Target, TrendingUp, Wallet];
