"""
Resolve template "evidence sources" against a real BP structure.

Both investor templates declare where their content comes from as a list of
`(tab_name, card_title)` candidates. That worked when the card taxonomy was
assumed fixed, but the entrepreneur agent writes card titles freely — it
produces "Problem Solution" where the memo expects "Problem Statement",
"Financial Projections" where it expects "Revenue Projections", and a single
"Team" card where it expects "Founders". Some declared tabs ("Risks",
"Operations", "Funding") aren't in the 8-tab template at all, so those
sections could never populate.

The result was a memo where 5 of 7 sections rendered "(no content provided)"
against a BP holding ~60k characters, and a scorecard where 1 of 18 evidence
lookups resolved.

This module replaces exact-pair lookup with a widening cascade:

    1. exact          (tab, card) after normalisation
    2. near-title     same tab, card titles that contain one another
    3. cross-tab      the card title matches under a DIFFERENT tab
                      (catches "Unit Economics" living under Business Model
                      while the template says Financials)
    4. tab fallback   any tab named in the sources exists → use its richest
                      card, since a section is better represented by adjacent
                      content than by "(no content provided)"

Matching is deliberately conservative: containment on normalised titles, not
edit distance, so "Market Size" never silently resolves to "Team".
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = ["CardIndex", "build_index", "resolve", "ascii_safe"]

_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# Typographic → ASCII fallbacks. Generated artefacts travel through CSV
# exports, ANSI-mode Excel and other legacy tooling that mangles anything
# beyond ASCII into mojibake ("·" → "Â·", "—" → "â€”"). Artefacts are
# working documents, not typography — trade the pretty punctuation for
# text that survives every viewer.
_ASCII_MAP = {
    "·": "|",   # ·
    "–": "-",   # –
    "—": "-",   # —
    "…": "...", # …
    "‘": "'", "’": "'",   # ‘ ’
    "“": '"', "”": '"',   # “ ”
    " ": " ",   # nbsp
    "•": "-",   # •
    "→": "->",  # →
    "×": "x",   # ×
}
_ASCII_TRANS = str.maketrans(_ASCII_MAP)


def ascii_safe(text: str) -> str:
    """Replace common typographic characters with ASCII equivalents."""
    return (text or "").translate(_ASCII_TRANS)


def _norm(s: str) -> str:
    """Lowercase, collapse every run of non-alphanumerics to one space."""
    return _NON_ALNUM.sub(" ", (s or "").lower()).strip()


class CardIndex:
    """Lookup structure over one BP's cards, keyed on normalised titles."""

    def __init__(self) -> None:
        # (tab_norm, card_norm) -> content
        self.exact: Dict[Tuple[str, str], str] = {}
        # tab_norm -> [(card_norm, content), ...] in document order
        self.by_tab: Dict[str, List[Tuple[str, str]]] = {}
        # card_norm -> [content, ...] across every tab
        self.by_card: Dict[str, List[str]] = {}

    def _richest(self, entries: Sequence[Tuple[str, str]]) -> Optional[str]:
        """Longest content wins — a stub beats nothing, prose beats a stub."""
        if not entries:
            return None
        return max((c for _, c in entries), key=len, default=None)


def build_index(bp: Dict[str, Any]) -> CardIndex:
    idx = CardIndex()
    for tab in bp.get("tabs", []) or []:
        tab_norm = _norm(tab.get("name") or "")
        for card in tab.get("cards", []) or []:
            content = (card.get("content_md") or "").strip()
            if not content:
                continue
            card_norm = _norm(card.get("title") or "")
            idx.exact[(tab_norm, card_norm)] = content
            idx.by_tab.setdefault(tab_norm, []).append((card_norm, content))
            idx.by_card.setdefault(card_norm, []).append(content)
    return idx


def _contains_either(a: str, b: str) -> bool:
    """True when one normalised title subsumes the other.

    Guarded on length so a short token can't match half the plan: "team" may
    match "team overview", but "ask" must not match "task breakdown".
    """
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) < 4:
        return False
    return f" {shorter} " in f" {longer} " or longer.startswith(shorter + " ")


def resolve(
    idx: CardIndex,
    sources: Sequence[Tuple[str, str]],
    *,
    allow_tab_fallback: bool = True,
    content_keywords: Sequence[str] = (),
) -> Optional[str]:
    """Best available content for a template section, or None.

    `content_keywords` is a last-resort widening: when no title matches,
    scan card CONTENT for the keywords and return the card that mentions
    them most (min 3 hits). Lets "Risks" evidence resolve from a plan that
    discusses risks inside e.g. its Financials tab.
    """
    pairs = [(_norm(t), _norm(c)) for t, c in sources]

    # 1 — exact
    for tab, card in pairs:
        hit = idx.exact.get((tab, card))
        if hit:
            return hit

    # 2 — near-title within the declared tab
    for tab, card in pairs:
        for card_norm, content in idx.by_tab.get(tab, []):
            if _contains_either(card_norm, card):
                return content

    # 3 — the card title exists, just filed under a different tab
    for _tab, card in pairs:
        for card_norm, contents in idx.by_card.items():
            if _contains_either(card_norm, card) and contents:
                return max(contents, key=len)

    # 4 — the tab exists but none of its cards matched by name
    if allow_tab_fallback:
        for tab, _card in pairs:
            entries = idx.by_tab.get(tab)
            if entries:
                return idx._richest(entries)

    # 5 — content-keyword scan across the whole plan
    if content_keywords:
        best, best_hits = None, 0
        for contents in idx.by_card.values():
            for content in contents:
                lowered = content.lower()
                hits = sum(lowered.count(k.lower()) for k in content_keywords)
                if hits > best_hits:
                    best, best_hits = content, hits
        if best is not None and best_hits >= 3:
            return best

    return None
