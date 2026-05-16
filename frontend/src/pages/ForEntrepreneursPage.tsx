/**
 * ForEntrepreneursPage — feature pitch for the entrepreneur persona.
 * Editorial Linear/Vercel aesthetic with serif italic accents.
 */

import { Link } from 'react-router-dom';
import {
  ArrowRight,
  BookOpenText,
  Check,
  FileSpreadsheet,
  Lock,
  Sparkles,
  UsersRound,
} from 'lucide-react';
import { MarketingNav } from '../components/MarketingNav';

export function ForEntrepreneursPage() {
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
          For entrepreneurs
        </div>
        <h1 className="hero-display" style={{ fontSize: 64, margin: 0, marginBottom: 16 }}>
          Co-author the boring parts.{' '}
          <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
            Keep the soul.
          </span>
        </h1>
        <p
          className="text-ink-muted mx-auto"
          style={{ fontSize: 17, maxWidth: 640, lineHeight: 1.55, marginBottom: 28 }}
        >
          Stop staring at a blank doc. Talk to a deep agent that interviews you,
          drafts every section grounded in your data room, reviews itself, and
          exports a ready-to-share investor pack.
        </p>
        <Link
          to="/signup"
          className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
          style={{ height: 40, padding: '0 16px', fontSize: 14 }}
        >
          Start building
          <ArrowRight className="w-3.5 h-3.5" />
        </Link>
      </section>

      {/* Three feature cards */}
      <section className="mx-auto" style={{ maxWidth: 1100, padding: '32px 32px 48px' }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 24 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            01 — WHAT YOU GET
          </span>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          <FeatureCard
            icon={<BookOpenText className="w-5 h-5" />}
            title="Deep Agent co-author"
            body="Eight tabs × N cards, drafted iteratively with HITL approvals. The agent reads your data room before writing — no hallucinations from the prompt."
          />
          <FeatureCard
            icon={<FileSpreadsheet className="w-5 h-5" />}
            title="Investor Pack export"
            body="One click → polished Excel + Word + PDF, with formulas wired and a deterministic review loop that catches contradictions before you send."
          />
          <FeatureCard
            icon={<UsersRound className="w-5 h-5" />}
            title="Selective follower access"
            body="Three-tier visibility per BP — private, followship, public. Approve investors one at a time. Your teaser shows; the rest stays yours."
          />
        </div>
      </section>

      {/* Method timeline */}
      <section className="mx-auto" style={{ maxWidth: 900, padding: '48px 32px' }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 24 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            02 — HOW IT FLOWS
          </span>
        </div>
        <h2
          className="hero-display"
          style={{ fontSize: 36, margin: 0, marginBottom: 28 }}
        >
          Four moments. One graph.
        </h2>
        <ol className="m-0 p-0 list-none flex flex-col gap-4">
          <Step
            n="01"
            title="You describe what you're building."
            body="Plain language, in a chat. The agent surfaces the gaps it would normally interview you for."
          />
          <Step
            n="02"
            title="Drop docs into the Data Room."
            body="Pitch decks, financial models, customer transcripts. The agent reads them before drafting any cards."
          />
          <Step
            n="03"
            title="The agent drafts → reviews → asks."
            body="Every commit goes through a HITL approval. Approve, reject, or edit-first. You're always in the loop."
          />
          <Step
            n="04"
            title="Flip the switch when you're ready."
            body="Followship-tier the BP and invite investors. Or keep it Private as long as you want — only your teaser leaks."
          />
        </ol>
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
          <Lock className="w-3 h-3" />
          Your BP is private by default.
        </div>
        <h2 className="hero-display" style={{ fontSize: 40, margin: 0, marginBottom: 12 }}>
          You stay in control.
        </h2>
        <p
          className="text-ink-muted mx-auto"
          style={{ fontSize: 14, maxWidth: 560, lineHeight: 1.6, marginBottom: 24 }}
        >
          Investors only see what you flip on. A 1–2 sentence teaser is enough
          to attract interest without exposing the whole plan.
        </p>
        <div className="flex justify-center gap-3 flex-wrap">
          <Link
            to="/signup"
            className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
            style={{ height: 40, padding: '0 16px', fontSize: 14 }}
          >
            Create my account
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
          <Link
            to="/for-investors"
            className="inline-flex items-center gap-2 rounded-md bg-bg border border-border-strong hover:bg-bg-subtle transition-colors text-ink"
            style={{ height: 40, padding: '0 16px', fontSize: 14, fontWeight: 500 }}
          >
            See the investor side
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
      <Check className="w-3 h-3 text-success" style={{ marginTop: 14 }} />
    </div>
  );
}

function Step({
  n,
  title,
  body,
}: {
  n: string;
  title: string;
  body: string;
}) {
  return (
    <li
      className="grid items-baseline gap-5 border-b border-dashed border-border"
      style={{ gridTemplateColumns: '48px 1fr', paddingBottom: 16 }}
    >
      <span
        className="font-mono text-ink-faint"
        style={{ fontSize: 12, letterSpacing: '0.04em' }}
      >
        {n}
      </span>
      <div>
        <div className="font-medium text-ink" style={{ fontSize: 16, marginBottom: 4 }}>
          {title}
        </div>
        <div className="text-ink-muted" style={{ fontSize: 13.5, lineHeight: 1.55 }}>
          {body}
        </div>
      </div>
    </li>
  );
}
