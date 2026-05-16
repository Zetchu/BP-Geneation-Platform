/**
 * ForInvestorsPage — feature pitch for the investor persona.
 * Slightly cooler tone (more navy/blue accents), same editorial bones.
 */

import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Sparkles,
  Search,
  ShieldCheck,
  FilePieChart,
  Globe2,
  Layers,
  Network,
} from 'lucide-react';
import { MarketingNav } from '../components/MarketingNav';

export function ForInvestorsPage() {
  return (
    <div className="min-h-screen bg-bg text-ink thin-scroll">
      <MarketingNav />

      {/* Hero */}
      <section
        className="mx-auto"
        style={{ maxWidth: 900, padding: '72px 32px 32px', textAlign: 'center' }}
      >
        <div
          className="inline-flex items-center gap-1.5 rounded-full text-ink-muted bg-bg-subtle border border-border"
          style={{ padding: '4px 10px', fontSize: 11, marginBottom: 24 }}
        >
          <Sparkles className="w-3 h-3 text-accent" />
          For investors
        </div>
        <h1 className="hero-display" style={{ fontSize: 64, margin: 0, marginBottom: 16 }}>
          Discover signal.{' '}
          <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
            Audit faster than you can read.
          </span>
        </h1>
        <p
          className="text-ink-muted mx-auto"
          style={{ fontSize: 17, maxWidth: 640, lineHeight: 1.55, marginBottom: 28 }}
        >
          Browse discoverable founders, follow the ones you like, and run your
          own deep agent to audit, summarise, and transform their plans into
          memos and scorecards — grounded in the cards they're built from.
        </p>
        <Link
          to="/signup"
          className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
          style={{ height: 40, padding: '0 16px', fontSize: 14 }}
        >
          Get an investor account
          <ArrowRight className="w-3.5 h-3.5" />
        </Link>
      </section>

      {/* Capabilities */}
      <section className="mx-auto" style={{ maxWidth: 1100, padding: '32px 32px 48px' }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 24 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            01 — CAPABILITIES
          </span>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          <FeatureCard
            icon={<Globe2 className="w-5 h-5" />}
            title="Discover entrepreneurs"
            body="A curated feed of founders who chose to be discoverable. Reduced info first — name, company, BP teasers — even before you follow."
          />
          <FeatureCard
            icon={<Search className="w-5 h-5" />}
            title="Hybrid AI search"
            body="Natural-language queries get parsed into tag filters + vector search + LLM rerank. Sharp 0–10 fit scores per BP, with rationale you can audit."
          />
          <FeatureCard
            icon={<FilePieChart className="w-5 h-5" />}
            title="Audit · Memo · Scorecard"
            body="One-page memo (DOCX) and 10-axis weighted scorecard (XLSX), generated deterministically from any BP you can read. Editable in your tools."
          />
        </div>
      </section>

      {/* Access model */}
      <section className="mx-auto" style={{ maxWidth: 900, padding: '48px 32px' }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 24 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            02 — HOW ACCESS WORKS
          </span>
        </div>
        <h2
          className="hero-display"
          style={{ fontSize: 36, margin: 0, marginBottom: 28 }}
        >
          Three tiers.{' '}
          <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
            One graph.
          </span>
        </h2>
        <div className="grid gap-3" style={{ gridTemplateColumns: '1fr' }}>
          <TierRow
            tier="public"
            label="Public"
            body="Public BPs land in your feed automatically. Read in full, with no friction. Use them to calibrate your own thesis."
          />
          <TierRow
            tier="followship"
            label="Followship"
            body="Followship BPs unlock when the entrepreneur accepts your follow. You request → they accept → the full content unlocks."
          />
          <TierRow
            tier="private"
            label="Private"
            body="Private BPs stay private. You won't even see they exist unless the entrepreneur grants public/followship access."
          />
        </div>
      </section>

      {/* Closing CTA */}
      <section
        className="mx-auto"
        style={{ maxWidth: 880, padding: '48px 32px 32px', textAlign: 'center' }}
      >
        <div
          className="inline-flex items-center gap-2 text-ink-faint"
          style={{ fontSize: 12, marginBottom: 16 }}
        >
          <ShieldCheck className="w-3 h-3" />
          Follows, searches, and artefacts are scoped to your account.
        </div>
        <h2 className="hero-display" style={{ fontSize: 40, margin: 0, marginBottom: 12 }}>
          Ready to look at deals differently?
        </h2>
        <div className="flex justify-center gap-3 flex-wrap" style={{ marginTop: 24 }}>
          <Link
            to="/signup"
            className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
            style={{ height: 40, padding: '0 16px', fontSize: 14 }}
          >
            Sign up as an investor
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
          <Link
            to="/for-entrepreneurs"
            className="inline-flex items-center gap-2 rounded-md bg-bg border border-border-strong hover:bg-bg-subtle transition-colors text-ink"
            style={{ height: 40, padding: '0 16px', fontSize: 14, fontWeight: 500 }}
          >
            See the entrepreneur side
          </Link>
        </div>
      </section>

      <footer
        className="text-center text-ink-faint border-t border-border"
        style={{ padding: '40px 32px', marginTop: 40, fontSize: 11 }}
      >
        Built with Deep Agents · Kimi K2.5 · Neo4j
      </footer>
    </div>
  );
}

// ─── helpers ───────────────────────────────────────────────────────────

function FeatureCard({
  icon,
  title,
  body,
}: {
  icon: React.ReactNode;
  title: string;
  body: string;
}) {
  return (
    <div
      className="bg-bg border border-border hover:border-border-strong transition-colors"
      style={{ borderRadius: 12, padding: 20 }}
    >
      <div
        className="inline-flex items-center justify-center bg-bg-muted text-ink"
        style={{ width: 36, height: 36, borderRadius: 8, marginBottom: 14 }}
      >
        {icon}
      </div>
      <h3 className="font-medium text-ink" style={{ fontSize: 15, marginBottom: 6 }}>
        {title}
      </h3>
      <p className="text-ink-muted m-0" style={{ fontSize: 13, lineHeight: 1.55 }}>
        {body}
      </p>
    </div>
  );
}

function TierRow({
  tier,
  label,
  body,
}: {
  tier: 'private' | 'followship' | 'public';
  label: string;
  body: string;
}) {
  return (
    <div
      className="bg-bg border border-border"
      style={{
        borderRadius: 12,
        padding: 20,
        display: 'grid',
        gridTemplateColumns: '120px 1fr',
        gap: 24,
        alignItems: 'baseline',
      }}
    >
      <span className={`pill pill-${tier} self-start`} style={{ fontSize: 11 }}>
        {label}
      </span>
      <p className="text-ink m-0" style={{ fontSize: 13.5, lineHeight: 1.6 }}>
        {body}
      </p>
    </div>
  );
}

void [Layers, Network];
