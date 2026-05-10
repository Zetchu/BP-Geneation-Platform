/**
 * NotFoundPage — explicit 404 surface, replaces the previous silent
 * redirect to "/" when a URL didn't match any route.
 *
 * Shows the URL the user tried and offers a role-aware "primary
 * destination" plus the public landing as a fallback. Logged-out users
 * get the marketing entry; entrepreneurs get their workspace home;
 * investors their feed; admins the dashboard.
 */

import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft, Compass } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

export function NotFoundPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user } = useAuth();

  const primary = (() => {
    if (!user) return { label: 'Go to home', to: '/' };
    if (user.role === 'admin') return { label: 'Admin dashboard', to: '/admin' };
    if (user.role === 'investor' && user.profile_id)
      return { label: 'Investor feed', to: `/investor/${user.profile_id}` };
    if (user.role === 'entrepreneur')
      return { label: 'Your workspace', to: '/app/entrepreneur' };
    return { label: 'Continue', to: '/app' };
  })();

  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-bg-subtle p-8">
      <div className="text-center max-w-md">
        <Compass
          className="mx-auto text-ink-faint"
          style={{ width: 32, height: 32, marginBottom: 14 }}
        />
        <div
          className="font-mono tracking-widest-em text-ink-faint"
          style={{ fontSize: 10, marginBottom: 10 }}
        >
          404 · NOT FOUND
        </div>
        <h1
          className="text-ink m-0"
          style={{ fontSize: 22, fontWeight: 500, marginBottom: 8 }}
        >
          That page doesn't exist
        </h1>
        <p
          className="text-ink-muted m-0"
          style={{ fontSize: 13, marginBottom: 6 }}
        >
          We couldn't find anything at:
        </p>
        <code
          className="inline-block bg-bg-muted text-ink-muted rounded-sm font-mono"
          style={{
            fontSize: 11,
            padding: '4px 10px',
            marginBottom: 22,
            maxWidth: '100%',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {location.pathname}
        </code>
        <div className="flex items-center justify-center gap-2">
          <button
            onClick={() => navigate(-1)}
            className="inline-flex items-center gap-1.5 rounded-sm bg-bg border border-border-strong hover:bg-bg-muted text-ink transition-colors"
            style={{ height: 30, padding: '0 12px', fontSize: 12, fontWeight: 500 }}
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Back
          </button>
          <Link
            to={primary.to}
            className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity no-underline"
            style={{ height: 30, padding: '0 14px', fontSize: 12, fontWeight: 500 }}
          >
            {primary.label}
          </Link>
        </div>
      </div>
    </div>
  );
}
