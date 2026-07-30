/**
 * AppRouter — `/app` is the post-login landing. Routes the user to their
 * role-specific home:
 *   entrepreneur → /workspace/:profile_id
 *   investor     → /investor/:profile_id
 *   admin        → /admin (placeholder until P8)
 */

import { Loader2 } from 'lucide-react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

export function AppRouter() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="w-8 h-8 animate-spin text-ink-faint" />
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login?next=/app" replace />;
  }

  if (user.role === 'admin') {
    return <Navigate to="/admin" replace />;
  }

  if (!user.profile_id) {
    return (
      <div className="min-h-screen flex items-center justify-center p-8">
        <div className="text-center max-w-md">
          <h1 className="text-xl font-semibold mb-2">No profile attached</h1>
          <p className="text-sm text-ink-muted">
            Your account exists but has no entrepreneur/investor profile.
            An admin must attach one for you.
          </p>
        </div>
      </div>
    );
  }

  if (user.role === 'entrepreneur') {
    return <Navigate to="/app/entrepreneur" replace />;
  }
  return <Navigate to={`/investor/${user.profile_id}`} replace />;
}
