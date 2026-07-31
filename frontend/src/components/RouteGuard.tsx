/**
 * RouteGuard — wraps a route element. Redirects unauthed users to /login
 * (preserving the originally-requested URL via the `next` query param).
 *
 * Optional `requireRole` enforces specific roles; mismatched role →
 * redirected to /app (the role router) which lands them in their own
 * home.
 */

import { Loader2 } from 'lucide-react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth, type Role } from '../contexts/AuthContext';

interface Props {
  children: React.ReactElement;
  requireRole?: Role | Role[];
}

export function RouteGuard({ children, requireRole }: Props) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-ink-faint" />
      </div>
    );
  }

  if (!user) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }

  if (requireRole) {
    const allowed = Array.isArray(requireRole) ? requireRole : [requireRole];
    if (!allowed.includes(user.role)) {
      return <Navigate to="/app" replace />;
    }
  }

  // Identity pinning: an investor editing the URL to another investor's id
  // would only get raw 403s from the API (which now verifies the JWT) — give
  // them a clean redirect to their own workspace instead.
  if (user.role === 'investor' && user.profile_id) {
    const m = location.pathname.match(/^\/investor\/([^/]+)(\/.*)?$/);
    if (m && m[1] !== user.profile_id) {
      return (
        <Navigate
          to={`/investor/${user.profile_id}${m[2] ?? ''}`}
          replace
        />
      );
    }
  }

  return children;
}
