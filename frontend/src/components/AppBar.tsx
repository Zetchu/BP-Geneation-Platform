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
              const active = t.isActive(location);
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
        {/* No notifications bell: there is no notification system to hang off
            it (no Notification node/service/route, and follow requests emit no
            event). A control that can never do anything is worse than none. */}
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

interface NavTab {
  label: string;
  to: string;
  /** Explicit predicate rather than a substring match — Discover and
   *  Following share a pathname and differ only by query string, and the old
   *  `pathname.includes('/investor')` test also lit Discover up while you
   *  were on `/investor/:id/storage`. */
  isActive: (loc: { pathname: string; search: string }) => boolean;
}

function navTabsFor(persona: Role, profileId?: string | null): NavTab[] {
  if (persona === 'investor') {
    const home = profileId ? `/investor/${profileId}` : '/app';
    const onStorage = (l: { pathname: string }) => l.pathname.includes('/storage');
    const onFollowing = (l: { search: string }) =>
      new URLSearchParams(l.search).get('tab') === 'following';
    return [
      {
        label: 'Discover',
        to: home,
        isActive: (l) =>
          l.pathname.startsWith('/investor') && !onStorage(l) && !onFollowing(l),
      },
      {
        label: 'Storage',
        to: profileId ? `/investor/${profileId}/storage` : '/app',
        isActive: onStorage,
      },
      {
        // The Following tab already exists on the Discover page; it just had
        // no way to be selected from the URL.
        label: 'Following',
        to: `${home}?tab=following`,
        isActive: (l) => l.pathname.startsWith('/investor') && onFollowing(l),
      },
    ];
  }
  // Entrepreneur: "Plans" and "Data Room" both pointed at /app/entrepreneur —
  // the page you were already on — and "Settings" at a page that doesn't
  // exist. The home page IS the plans list, and the Data Room lives inside a
  // workspace because it needs a bpId.
  return [
    {
      label: 'Workspace',
      to: '/app/entrepreneur',
      isActive: (l) => l.pathname.startsWith('/app/entrepreneur'),
    },
  ];
}
