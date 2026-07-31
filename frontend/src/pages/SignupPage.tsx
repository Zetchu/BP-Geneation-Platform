/**
 * SignupPage — 50/50 split with persona segmented control.
 *
 * Step 1: pick role (entrepreneur or investor).
 * Step 2: profile fields (different per role).
 *
 * Right panel: same editorial dot-grid + quote as LoginPage.
 */

import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2, AlertCircle, ArrowLeft, ArrowRight, Building2, User } from 'lucide-react';
import { useAuth, type Role } from '../contexts/AuthContext';
import { Logo } from '../components/Logo';
import { Field, DividerWithText, EditorialPanel } from './LoginPage';

type SignupRole = Extract<Role, 'entrepreneur' | 'investor'>;
const MAX_BCRYPT_PASSWORD_BYTES = 72;

function getUtf8ByteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

export function SignupPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { signup } = useAuth();

  const [role, setRole] = useState<SignupRole>('entrepreneur');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [company, setCompany] = useState('');
  const [industry, setIndustry] = useState('');
  const [description, setDescription] = useState('');
  const [firm, setFirm] = useState('');
  const [thesis, setThesis] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const next = params.get('next') || '/app';

  const onSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);

    if (getUtf8ByteLength(password) > MAX_BCRYPT_PASSWORD_BYTES) {
      setError('Password cannot be longer than 72 bytes. Use a shorter password or truncate it manually.');
      return;
    }

    setBusy(true);
    try {
      await signup({
        email: email.trim(),
        password,
        role,
        name: name.trim(),
        ...(role === 'entrepreneur'
          ? {
              company: company.trim() || undefined,
              industry: industry.trim() || undefined,
              description: description.trim() || undefined,
            }
          : {
              firm: firm.trim() || undefined,
              thesis_md: thesis.trim() || undefined,
            }),
      });
      navigate(decodeURIComponent(next), { replace: true });
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } } };
      setError(e.response?.data?.detail || 'Signup failed — please retry.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen grid" style={{ gridTemplateColumns: '1fr 1fr' }}>
      <main className="flex flex-col bg-bg" style={{ padding: 48 }}>
        <Logo to="/" />

        <div
          className="flex-1 flex flex-col justify-center mx-auto w-full"
          style={{ maxWidth: 420 }}
        >
          <h1 className="hero-display" style={{ fontSize: 40, margin: 0, marginBottom: 8 }}>
            Welcome to{' '}
            <span className="font-serif-italic" style={{ color: 'var(--c-accent)' }}>
              BP Studio
            </span>
            .
          </h1>
          <p className="text-ink-muted" style={{ fontSize: 14, marginBottom: 24 }}>
            Pick the experience that fits you. You can always switch later.
          </p>

          {/* Persona segmented control */}
          <div
            className="grid bg-bg-muted rounded-md p-0.5"
            style={{ gridTemplateColumns: '1fr 1fr', marginBottom: 24 }}
          >
            <PersonaToggleButton
              active={role === 'entrepreneur'}
              onClick={() => setRole('entrepreneur')}
              icon={<User className="w-3.5 h-3.5" />}
              label="I'm an entrepreneur"
            />
            <PersonaToggleButton
              active={role === 'investor'}
              onClick={() => setRole('investor')}
              icon={<Building2 className="w-3.5 h-3.5" />}
              label="I'm an investor"
            />
          </div>

          <form onSubmit={onSubmit} className="flex flex-col gap-3.5">
            <Field label="Your name">
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                style={{ height: 36, fontSize: 13 }}
              />
            </Field>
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
            <Field label="Password" hint="At least 6 characters. Max 72 bytes for bcrypt.">
              <input
                type="password"
                autoComplete="new-password"
                required
                minLength={6}
                maxLength={72}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                style={{ height: 36, fontSize: 13 }}
              />
            </Field>

            {role === 'entrepreneur' ? (
              <>
                <Field label="Company">
                  <input
                    value={company}
                    onChange={(e) => setCompany(e.target.value)}
                    placeholder="e.g., VectorFlow"
                    className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                    style={{ height: 36, fontSize: 13 }}
                  />
                </Field>
                <Field label="Industry">
                  <input
                    value={industry}
                    onChange={(e) => setIndustry(e.target.value)}
                    placeholder="e.g., AI infrastructure"
                    className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                    style={{ height: 36, fontSize: 13 }}
                  />
                </Field>
                <Field label="Short description">
                  <textarea
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    rows={2}
                    placeholder="What you're building, in a sentence or two."
                    className="w-full bg-bg border border-border-strong rounded-sm px-3 py-2 outline-none focus:border-accent focus:shadow-glow transition-all resize-none"
                    style={{ fontSize: 13, lineHeight: 1.5 }}
                  />
                </Field>
              </>
            ) : (
              <>
                <Field label="Firm">
                  <input
                    value={firm}
                    onChange={(e) => setFirm(e.target.value)}
                    placeholder="e.g., Carthage Capital"
                    className="w-full bg-bg border border-border-strong rounded-sm px-3 outline-none focus:border-accent focus:shadow-glow transition-all"
                    style={{ height: 36, fontSize: 13 }}
                  />
                </Field>
                <Field label="Thesis (markdown)">
                  <textarea
                    value={thesis}
                    onChange={(e) => setThesis(e.target.value)}
                    rows={3}
                    placeholder="e.g., Pre-seed/seed in MENA fintech, B2B SaaS, climatetech."
                    className="w-full bg-bg border border-border-strong rounded-sm px-3 py-2 outline-none focus:border-accent focus:shadow-glow transition-all font-mono resize-none"
                    style={{ fontSize: 12, lineHeight: 1.5 }}
                  />
                </Field>
              </>
            )}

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
              className="w-full inline-flex items-center justify-center gap-2 rounded-sm bg-ink text-bg font-medium hover:opacity-90 disabled:opacity-50 transition-opacity mt-2"
              style={{ height: 40, fontSize: 14 }}
            >
              {busy && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy ? 'Creating account…' : 'Create account'}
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

          <p className="text-ink-muted text-center" style={{ fontSize: 13, marginTop: 24 }}>
            Already have an account?{' '}
            <Link
              to={`/login${params.get('next') ? `?next=${encodeURIComponent(next)}` : ''}`}
              className="text-accent hover:underline font-medium"
            >
              Sign in
            </Link>
          </p>
        </div>

        <Link
          to="/"
          className="text-ink-faint hover:text-ink-muted self-start inline-flex items-center gap-1"
          style={{ fontSize: 12 }}
        >
          <ArrowLeft className="w-3 h-3" /> Back to home
        </Link>
      </main>

      <EditorialPanel />
    </div>
  );
}

// ─── Persona segmented control ────────────────────────────────────────

function PersonaToggleButton({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center justify-center gap-2 rounded-md transition-all ${
        active
          ? 'bg-bg text-ink shadow-sm font-medium'
          : 'text-ink-muted hover:text-ink'
      }`}
      style={{ height: 32, fontSize: 12.5 }}
    >
      {icon}
      {label}
    </button>
  );
}
