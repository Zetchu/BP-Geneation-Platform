/**
 * AppBar — top chrome shared across every authed surface.
 *
 * Layout: Logo · vertical-rule · NavTabs · (right slot) · Bell · UserMenu
 * Height: 52px, white bg, bottom border. Sticky by default.
 *
 * NavTabs are persona-aware (entrepreneur vs investor see different
 * primary surfaces). The active route is detected from `useLocation`.
 */

import { ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Bell } from 'lucide-react';
import { useAuth, type Role } from '../contexts/AuthContext';
import { Logo } from './Logo';
import { Avatar } from './Avatar';
import { UserMenu } from './UserMenu';

interface Props {
  /** Optional right-side slot for page-specific actions (e.g. "+ New BP"). */
  right?: ReactNode;
  /** Hide the nav (used on focused surfaces like the workspace). */
  bare?: boolean;
}

export function AppBar({ right, bare = false }: Props) {
  const { user, profile } = useAuth();
  const location = useLocation();

  const persona: Role = user?.role === 'investor' ? 'investor' : 'entrepreneur';
  const tabs = navTabsFor(persona, user?.profile_id);

  const subtitle =
    profile && 'firm' in profile && profile.firm
      ? profile.firm
      : profile && 'company' in profile && profile.company
        ? profile.company
        : user?.role
          ? user.role.charAt(0).toUpperCase() + user.role.slice(1)
          : '';

  return (
    <header
      className="sticky top-0 z-30 flex items-center bg-bg border-b border-border shrink-0"
      style={{ height: 52, paddingInline: 20 }}
    >
      <Logo size="sm" to="/app" />

      {!bare && (
        <>
          <span className="mx-4 h-4 w-px bg-border" aria-hidden />
          <nav className="flex gap-1 text-[13px]">
            {tabs.map((t) => {
              // `match` may be a path prefix (`/investor`) or a fragment to
              // include (`/storage`). Use `includes` so nested paths like
              // `/investor/:id/storage` light up the Storage tab.
              const active = location.pathname.includes(t.match);
              return (
                <Link
                  key={t.label}
                  to={t.to}
                  className={`relative px-2.5 py-1.5 rounded-md transition-colors ${
                    active
                      ? 'text-ink font-medium'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                  style={{ fontSize: 13 }}
                >
                  {t.label}
                  {active && (
                    <span
                      aria-hidden
                      className="absolute bg-ink rounded-sm"
                      style={{
                        left: 10,
                        right: 10,
                        bottom: -16,
                        height: 2,
                      }}
                    />
                  )}
                </Link>
              );
            })}
          </nav>
        </>
      )}

      <div className="ml-auto flex items-center gap-3">
        {right}
        <button
          type="button"
          className="inline-flex items-center justify-center text-ink-muted hover:text-ink hover:bg-bg-muted rounded-md transition-colors"
          style={{ width: 28, height: 28 }}
          title="Notifications (coming soon)"
          aria-label="Notifications"
        >
          <Bell className="w-3.5 h-3.5" />
        </button>
        {user ? (
          <div className="flex items-center gap-2">
            <Avatar
              name={
                (profile && 'name' in profile && profile.name) ||
                user.email ||
                'You'
              }
              size={26}
            />
            <div style={{ fontSize: 12, lineHeight: 1.2 }} className="hidden sm:block">
              <div className="font-medium">
                {(profile && 'name' in profile && profile.name) ||
                  user.email ||
                  'You'}
              </div>
              <div
                className="text-ink-faint"
                style={{ fontSize: 11 }}
              >
                {subtitle}
              </div>
            </div>
            <UserMenu />
          </div>
        ) : null}
      </div>
    </header>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function navTabsFor(persona: Role, profileId?: string | null) {
  if (persona === 'investor') {
    return [
      { label: 'Discover', to: profileId ? `/investor/${profileId}` : '/app', match: '/investor' },
      { label: 'Storage', to: profileId ? `/investor/${profileId}/storage` : '/app', match: '/storage' },
      { label: 'Following', to: profileId ? `/investor/${profileId}` : '/app', match: '/__following__' },
      { label: 'Settings', to: '/app', match: '/__settings__' },
    ];
  }
  return [
    { label: 'Workspace', to: '/app/entrepreneur', match: '/app/entrepreneur' },
    { label: 'Plans', to: '/app/entrepreneur', match: '/__plans__' },
    { label: 'Data Room', to: '/app/entrepreneur', match: '/__dataroom__' },
    { label: 'Settings', to: '/app', match: '/__settings__' },
  ];
}
