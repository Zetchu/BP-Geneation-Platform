/**
 * Logo — squircle + italic serif "b" + accent dot.
 *
 * The accent dot in the corner is the brand metaphor: BPs are *written*,
 * not filed. The dot is a writing-cursor marker.
 */

import { Link } from 'react-router-dom';

interface Props {
  size?: 'sm' | 'md' | 'lg';
  withText?: boolean;
  to?: string;
  className?: string;
}

export function Logo({ size = 'md', withText = true, to, className = '' }: Props) {
  const dim = size === 'sm' ? 22 : size === 'lg' ? 36 : 28;
  const wrapper = (
    <span
      className={`inline-flex items-center gap-2.5 ${className}`}
      style={{ lineHeight: 1 }}
    >
      <span
        className="logo-mark"
        style={{
          width: dim,
          height: dim,
          fontSize: dim * 0.62,
          borderRadius: dim * 0.25,
        }}
      >
        <span style={{ marginTop: -1 }}>b</span>
      </span>
      {withText && (
        <span
          style={{
            fontWeight: 600,
            fontSize: 14,
            letterSpacing: '-0.02em',
          }}
        >
          BP{' '}
          <span
            style={{
              fontFamily: 'var(--font-serif)',
              fontStyle: 'italic',
              fontWeight: 400,
            }}
          >
            Studio
          </span>
        </span>
      )}
    </span>
  );
  if (to) {
    return (
      <Link
        to={to}
        style={{ textDecoration: 'none', color: 'inherit' }}
        className="inline-flex items-center"
      >
        {wrapper}
      </Link>
    );
  }
  return wrapper;
}
