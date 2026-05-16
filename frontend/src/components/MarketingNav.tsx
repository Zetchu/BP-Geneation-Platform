/**
 * MarketingNav — translucent sticky nav for the public marketing pages.
 *
 *   Logo · For entrepreneurs · For investors · Method · Changelog          Sign in · Get started
 */

import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { Logo } from './Logo';

export function MarketingNav() {
  const { user, loading } = useAuth();

  return (
    <header
      className="sticky top-0 z-30 flex items-center"
      style={{
        height: 56,
        background: 'rgba(255,255,255,0.85)',
        backdropFilter: 'blur(10px)',
        borderBottom: '1px solid var(--c-border)',
        paddingInline: 32,
      }}
    >
      <Logo to="/" />
      <nav
        className="ml-10 hidden md:flex items-center gap-6"
        style={{ fontSize: 13, color: 'var(--c-text-muted)' }}
      >
        <Link to="/for-entrepreneurs" className="hover:text-ink transition-colors">
          For entrepreneurs
        </Link>
        <Link to="/for-investors" className="hover:text-ink transition-colors">
          For investors
        </Link>
        <a className="hover:text-ink transition-colors cursor-default opacity-60">
          Method
        </a>
        <a className="hover:text-ink transition-colors cursor-default opacity-60">
          Changelog
        </a>
      </nav>

      <div className="ml-auto flex items-center gap-2">
        {loading ? null : user ? (
          <Link
            to="/app"
            className="inline-flex items-center gap-1.5 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
            style={{ height: 26, padding: '0 10px', fontSize: 12 }}
          >
            Open app
            <ArrowRight className="w-3 h-3" />
          </Link>
        ) : (
          <>
            <Link
              to="/login"
              className="inline-flex items-center text-ink-muted hover:text-ink hover:bg-bg-muted rounded-md transition-colors"
              style={{ height: 26, padding: '0 10px', fontSize: 12 }}
            >
              Sign in
            </Link>
            <Link
              to="/signup"
              className="inline-flex items-center gap-1.5 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
              style={{ height: 26, padding: '0 10px', fontSize: 12 }}
            >
              Get started
              <ArrowRight className="w-3 h-3" />
            </Link>
          </>
        )}
      </div>
    </header>
  );
}
