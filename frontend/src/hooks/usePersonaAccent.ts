/**
 * Claims the persona accent palette for as long as the component is mounted.
 *
 * `html[data-accent="<name>"]` re-declares --c-accent / -hover / -text; the
 * soft and muted variants derive from those via color-mix, so every
 * accent-* utility, pill, focus ring and CopilotKit surface follows for free
 * (see index.css).
 *
 * This lives in a hook because the accent was previously set only inside
 * App.tsx's InvestorCopilotKit provider. Investor routes that don't mount a
 * chat — the entrepreneur public profile and the storage page — therefore
 * rendered with the entrepreneur's indigo while the investor was mid-flow in
 * a green-accented app. Chat-less pages shouldn't have to mount a CopilotKit
 * provider just to get the right colour.
 */

import { useEffect } from 'react';

export type AccentName = 'ink' | 'forest' | 'ochre' | 'magenta';

export function usePersonaAccent(accent: AccentName) {
  useEffect(() => {
    const previous = document.documentElement.dataset.accent;
    document.documentElement.dataset.accent = accent;
    return () => {
      // Restore rather than blindly delete: a parent provider may have set
      // the accent before us, and unmounting a child shouldn't drop it.
      if (previous) document.documentElement.dataset.accent = previous;
      else delete document.documentElement.dataset.accent;
    };
  }, [accent]);
}
