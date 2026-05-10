/**
 * LoginPage — 50/50 split. Form left, editorial right.
 *
 * Editorial right: dot-grid bg + floating quote card with founder badge.
 */

import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2, AlertCircle, ArrowRight } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { Logo } from '../components/Logo';
import { Avatar } from '../components/Avatar';

export function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { login } = useAuth();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const next = params.get('next') || '/app';

  const onSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email.trim(), password);
      navigate(decodeURIComponent(next), { replace: true });
    } catch (err: unknown) {
      const e = err as {
        response?: { status?: number; data?: { detail?: string } };
      };
      setError(
        e.response?.data?.detail ||
          (e.response?.status === 401
            ? 'Invalid email or password.'
            : 'Login failed — please retry.'),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="min-h-screen grid"
      style={{ gridTemplateColumns: '1fr 1fr' }}
    >
      {/* ─── Left: form ───────────────────────────────────────── */}
      <main className="flex flex-col bg-bg" style={{ padding: 48 }}>
        <Logo to="/" />

        <div
          className="flex-1 flex flex-col justify-center mx-auto w-full"
          style={{ maxWidth: 380 }}
        >
          <h1 className="hero-display" style={{ fontSize: 40, margin: 0, marginBottom: 8 }}>
            Welcome back to{' '}
            <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
              BP Studio
            </span>
            .
          </h1>
          <p className="text-ink-muted" style={{ fontSize: 14, marginBottom: 28 }}>
            Sign in to your workspace.
          </p>

          <form onSubmit={onSubmit} className="flex flex-col gap-4">
            <Field label="Email">
              <input
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                style={{ height: 36, fontSize: 13 }}
              />
            </Field>
            <Field label="Password">
              <input
                type="password"
                autoComplete="current-password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                style={{ height: 36, fontSize: 13 }}
              />
            </Field>

            {error && (
              <div
                className="flex items-start gap-2 rounded-sm border border-danger/30 bg-danger-soft text-danger"
                style={{ padding: '8px 10px', fontSize: 12 }}
              >
                <AlertCircle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={busy}
              className="w-full inline-flex items-center justify-center gap-2 rounded-sm bg-ink text-bg font-medium hover:opacity-90 disabled:opacity-50 transition-opacity"
              style={{ height: 40, fontSize: 14 }}
            >
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy ? 'Signing in…' : 'Sign in'}
              {!busy && <ArrowRight className="w-3.5 h-3.5" />}
            </button>

            <DividerWithText label="or" />

            <button
              type="button"
              disabled
              className="w-full inline-flex items-center justify-center gap-2 rounded-sm bg-bg border border-border-strong text-ink-muted opacity-60 cursor-not-allowed"
              style={{ height: 40, fontSize: 13 }}
              title="Coming soon"
            >
              Continue with Google
            </button>
          </form>

          <p className="text-ink-muted text-center" style={{ fontSize: 13, marginTop: 28 }}>
            New to BP Studio?{' '}
            <Link
              to={`/signup${params.get('next') ? `?next=${encodeURIComponent(next)}` : ''}`}
              className="text-accent hover:underline font-medium"
            >
              Create an account
            </Link>
          </p>
        </div>

        <Link
          to="/"
          className="text-ink-faint hover:text-ink-muted self-start"
          style={{ fontSize: 12 }}
        >
          ← Back to home
        </Link>
      </main>

      {/* ─── Right: editorial ─────────────────────────────────── */}
      <EditorialPanel />
    </div>
  );
}

// ─── helpers (shared with SignupPage) ─────────────────────────────────

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span
        className="tracking-widest-em text-ink-faint"
        style={{ fontSize: 10 }}
      >
        {label}
      </span>
      {children}
      {hint && (
        <span className="text-ink-faint" style={{ fontSize: 11 }}>
          {hint}
        </span>
      )}
    </label>
  );
}

export function DividerWithText({ label }: { label: string }) {
  return (
    <div className="relative flex items-center" style={{ marginBlock: 4 }}>
      <span className="flex-1 h-px bg-border" />
      <span
        className="text-ink-faint font-mono"
        style={{ fontSize: 10, padding: '0 10px' }}
      >
        {label}
      </span>
      <span className="flex-1 h-px bg-border" />
    </div>
  );
}

export function EditorialPanel() {
  return (
    <aside
      className="relative bg-bg-subtle hidden md:flex items-center justify-center overflow-hidden"
      style={{
        backgroundImage:
          'radial-gradient(circle, rgba(0,0,0,0.08) 1px, transparent 1px)',
        backgroundSize: '18px 18px',
      }}
    >
      {/* Soft fade so the dot grid is barely there at edges */}
      <div
        className="absolute inset-0"
        style={{
          background:
            'radial-gradient(ellipse at center, transparent 0%, rgba(250,250,249,0.85) 70%)',
          pointerEvents: 'none',
        }}
      />

      <div className="relative z-10" style={{ maxWidth: 480, padding: 32 }}>
        <div className="flex items-baseline gap-3" style={{ marginBottom: 24 }}>
          <span className="accent-bar" />
          <span
            className="tracking-widest-em text-ink-muted"
            style={{ fontSize: 11 }}
          >
            FROM A FOUNDER
          </span>
        </div>

        <blockquote
          className="font-serif-italic text-ink m-0"
          style={{ fontSize: 28, lineHeight: 1.25, letterSpacing: '-0.01em' }}
        >
          “The agent didn't write our plan for us — it interviewed us, then
          drafted the dull half so we could spend our brains on the rest.”
        </blockquote>

        <div className="flex items-center gap-3" style={{ marginTop: 28 }}>
          <Avatar name="Imane Zerkouk" size={36} />
          <div>
            <div className="font-medium text-ink" style={{ fontSize: 13 }}>
              Imane Zerkouk
            </div>
            <div className="text-ink-faint" style={{ fontSize: 11.5 }}>
              CEO · VectorFlow · Series A
            </div>
          </div>
        </div>

        <div
          className="bg-bg border border-border absolute"
          style={{
            right: 32,
            bottom: 32,
            padding: '8px 12px',
            borderRadius: 999,
            fontSize: 11,
            color: 'var(--c-text-muted)',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <span
            className="rounded-full bg-success"
            style={{ width: 6, height: 6 }}
          />
          12 founders, 5 investors in beta
        </div>
      </div>
    </aside>
  );
}
