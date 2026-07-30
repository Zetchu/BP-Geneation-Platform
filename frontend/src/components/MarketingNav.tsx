/**
 * MarketingNav — translucent sticky nav for the public marketing pages.
 *
 *   Logo · For entrepreneurs · For investors · Method · Changelog          Sign in · Get started
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Menu, X } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { Logo } from './Logo';

const NAV_LINKS = [
  { to: '/for-entrepreneurs', label: 'For entrepreneurs' },
  { to: '/for-investors', label: 'For investors' },
];

export function MarketingNav() {
  const { user, loading } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <header
      className="sticky top-0 z-30"
      style={{
        background: 'rgba(255,255,255,0.85)',
        backdropFilter: 'blur(10px)',
        borderBottom: '1px solid var(--c-border)',
      }}
    >
      <div
        className="flex items-center"
        style={{ height: 56, paddingInline: 32 }}
      >
        <Logo to="/" />
        <nav
          className="ml-10 hidden md:flex items-center gap-6"
          style={{ fontSize: 13, color: 'var(--c-text-muted)' }}
        >
          {NAV_LINKS.map((link) => (
            <Link
              key={link.to}
              to={link.to}
              className="hover:text-ink transition-colors"
            >
              {link.label}
            </Link>
          ))}
        </nav>

        <div className="ml-auto hidden md:flex items-center gap-2">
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

        <button
          onClick={() => setMenuOpen((v) => !v)}
          className="ml-auto md:hidden inline-flex items-center justify-center text-ink-muted hover:text-ink"
          style={{ width: 32, height: 32 }}
          aria-label={menuOpen ? 'Close menu' : 'Open menu'}
          aria-expanded={menuOpen}
        >
          {menuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </button>
      </div>

      {menuOpen && (
        <nav
          className="md:hidden flex flex-col border-t border-border"
          style={{ padding: '8px 32px 16px', fontSize: 14 }}
        >
          {NAV_LINKS.map((link) => (
            <Link
              key={link.to}
              to={link.to}
              onClick={() => setMenuOpen(false)}
              className="text-ink-muted hover:text-ink transition-colors"
              style={{ padding: '10px 0' }}
            >
              {link.label}
            </Link>
          ))}
          <div
            className="flex items-center gap-3"
            style={{ marginTop: 8 }}
          >
            {loading ? null : user ? (
              <Link
                to="/app"
                onClick={() => setMenuOpen(false)}
                className="inline-flex items-center gap-1.5 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
                style={{ height: 32, padding: '0 12px', fontSize: 13 }}
              >
                Open app
                <ArrowRight className="w-3 h-3" />
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  onClick={() => setMenuOpen(false)}
                  className="inline-flex items-center text-ink-muted hover:text-ink hover:bg-bg-muted rounded-md transition-colors"
                  style={{ height: 32, padding: '0 12px', fontSize: 13 }}
                >
                  Sign in
                </Link>
                <Link
                  to="/signup"
                  onClick={() => setMenuOpen(false)}
                  className="inline-flex items-center gap-1.5 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
                  style={{ height: 32, padding: '0 12px', fontSize: 13 }}
                >
                  Get started
                  <ArrowRight className="w-3 h-3" />
                </Link>
              </>
            )}
          </div>
        </nav>
      )}
    </header>
  );
}
