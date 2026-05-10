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
        <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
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

  return children;
}
