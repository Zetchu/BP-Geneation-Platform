"""
RAG Service — hierarchy-aware tag-RAG (P7).

Pipeline (P7 rebuild):

  1. Parse query → {tag_filters: {ns: [values]}, residual}.
  2. Resolve tag values → approved master tag ids (via :MERGED_INTO).
  3. Expand via hierarchy → master ids + all :CHILD_OF descendants.
  4. Match BPs:
       BP-level :TAGGED with any expanded tag id, OR
       any of its Cards :TAGGED with any expanded tag id.
  5. Intersect with visible_bps_for(investor_id) — visibility-safe.
  6. Score per BP:
       - namespace_match_pct  : how many query namespaces matched
       - bp_level_weight       : BP-level matches > card-level
       - depth_bonus           : deeper child match > broader root match
  7. (Optional) LLM rerank → fit score 0-10 + rationale.

Card-level embeddings are retained for snippet precision — once we've
picked a BP via tags, we use the existing card embedding search to find
the best matching card snippet for the rationale ("matches via card
'Risk Factors' tagged 'mena-banking-licence'").

Embedding-RAG track (BP-level summary embeddings + 2-track fusion) is
parked as v2 roadmap.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Set

from app.core.neo4j_db import neo4j_conn
from app.services import embedding_service
from app.services.tagging_service import (
    TAG_NAMESPACES,
    VALID_NAMESPACES,
    _call_kimi_json,
    get_tagging_service,
)
from app.services.visibility_service import get_visibility_service

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"


class RAGService:
    def is_available(self) -> bool:
        return get_visibility_service().is_available()

    async def search(
        self,
        investor_id: str,
        query: str,
        top_k: int = 10,
        rerank: bool = True,
    ) -> Dict[str, Any]:
        """Hierarchy-aware tag-RAG search.

        Returns ranked BP results with rationale. Set `rerank=False` for
        a fast, deterministic ranking without an LLM call.
        """
        # ── 1. Parse query
        parsed = await _parse_query(query)
        tag_filters = parsed.get("tag_filters", {}) if parsed else {}
        residual = parsed.get("residual", query) if parsed else query
        logger.info(f"RAG parse: filters={tag_filters} residual='{residual}'")

        # ── 2 + 3. Resolve filters to master tag ids + expand via hierarchy
        #          (per namespace, so we keep namespace structure for scoring)
        per_ns_expanded_ids: Dict[str, Set[str]] = {}
        if tag_filters:
            for ns, values in tag_filters.items():
                if ns not in VALID_NAMESPACES:
                    continue
                roots = await _resolve_master_ids(ns, values)
                if not roots:
                    continue
                expanded = await get_tagging_service().expand_via_hierarchy(roots)
                per_ns_expanded_ids[ns] = set(expanded)

        # All expanded ids (any namespace) — for the BP/Card match query
        all_expanded_ids = {
            tid for s in per_ns_expanded_ids.values() for tid in s
        }
        # Map from tag_id → namespace for scoring downstream
        ns_by_tag_id: Dict[str, str] = {}
        for ns, ids in per_ns_expanded_ids.items():
            for tid in ids:
                ns_by_tag_id[tid] = ns

        # ── 4. Match BPs (BP-level OR card-level)
        bp_matches: Dict[str, Dict[str, Any]] = {}
        if all_expanded_ids:
            bp_matches = await _match_bps_by_tag_ids(list(all_expanded_ids), ns_by_tag_id)

        # ── 5. Visibility intersect
        visible = await get_visibility_service().visible_bps_for(
            investor_id, limit=500
        )
        visible_ids = {b["id"] for b in visible}
        bp_meta = {b["id"]: b for b in visible}

        if tag_filters and bp_matches:
            candidate_ids = [bid for bid in bp_matches if bid in visible_ids]
        elif tag_filters and not bp_matches:
            # Tag filters specified but no BPs match → empty result
            candidate_ids = []
        else:
            # No filters → all visible BPs are candidates
            candidate_ids = list(visible_ids)

        if not candidate_ids:
            return {
                "query": query,
                "parsed": {
                    "tag_filters": tag_filters,
                    "residual": residual,
                    "expanded_tag_ids": list(all_expanded_ids),
                },
                "candidates_count": 0,
                "results": [],
            }

        # ── 6. Score each candidate
        n_query_namespaces = len([ns for ns, v in tag_filters.items() if v])
        scored: List[Dict[str, Any]] = []
        for bid in candidate_ids:
            m = bp_matches.get(bid, {"bp_namespaces": set(), "card_namespaces": set(), "matches": []})
            bp_ns = m.get("bp_namespaces", set())
            card_ns = m.get("card_namespaces", set())
            # namespace_match_pct: how many query namespaces have at least one match
            matched_ns = bp_ns | card_ns
            ns_pct = (
                len(matched_ns) / n_query_namespaces if n_query_namespaces else 0.0
            )
            # bp_level_weight: BP-level matches count more
            bp_weight = len(bp_ns) * 1.0 + len(card_ns - bp_ns) * 0.5
            score = ns_pct * 10 + bp_weight
            scored.append(
                {
                    "bp_id": bid,
                    "matches": m.get("matches", []),
                    "score": score,
                    "matched_bp_namespaces": list(bp_ns),
                    "matched_card_namespaces": list(card_ns),
                }
            )

        # ── 7. Augment with best match snippet via existing card embeddings
        #       (cheap, we already have them) so the rationale can cite a card.
        try:
            [qvec] = await embedding_service.encode([residual or query])
            card_hits = await embedding_service.search_cards(
                query_vector=qvec,
                top_k=max(top_k * 3, 30),
                bp_filter=candidate_ids,
            )
            best_card_per_bp: Dict[str, Dict[str, Any]] = {}
            for h in card_hits:
                bid = h["bp_id"]
                if bid not in best_card_per_bp or h["score"] > best_card_per_bp[bid]["score"]:
                    best_card_per_bp[bid] = h
        except Exception as e:
            logger.warning(f"snippet augmentation skipped: {e}")
            best_card_per_bp = {}

        # Sort by score, take top-N
        scored.sort(key=lambda x: x["score"], reverse=True)
        ordered = scored[:top_k]

        # Optional LLM rerank
        if rerank and ordered:
            ranked = await _rerank_with_llm(
                query=query,
                ordered_scored=ordered,
                bp_meta=bp_meta,
                best_card_per_bp=best_card_per_bp,
            )
        else:
            ranked = [
                _shape_result(s, bp_meta, best_card_per_bp.get(s["bp_id"]), None)
                for s in ordered
            ]

        return {
            "query": query,
            "parsed": {
                "tag_filters": tag_filters,
                "residual": residual,
                "expanded_tag_ids": list(all_expanded_ids),
            },
            "candidates_count": len(candidate_ids),
            "results": ranked,
        }


# ─── Step 2: resolve master ids for a namespace + values ────────────────


async def _resolve_master_ids(namespace: str, values: List[str]) -> List[str]:
    """For each value in the namespace, find the master id. If the natural
    key (ns, value) points at a merged tag, follow :MERGED_INTO to the
    canonical. Skips unknown values (returns empty)."""
    if not neo4j_conn.is_connected() or not values:
        return []
    rows = await neo4j_conn.execute_query(
        """
        MATCH (t:Tag {platform: $platform, namespace: $ns})
        WHERE t.value IN $values
        OPTIONAL MATCH (t)-[:MERGED_INTO]->(canonical:Tag)
        WITH COALESCE(canonical, t) AS resolved
        WHERE resolved.status = 'approved'
        RETURN COLLECT(DISTINCT resolved.id) AS ids
        """,
        {"platform": PLATFORM, "ns": namespace, "values": [v.lower() for v in values]},
    )
    if not rows:
        return []
    return [i for i in rows[0]["ids"] if i]


# ─── Step 4: match BPs (BP-level OR card-level) ─────────────────────────


async def _match_bps_by_tag_ids(
    tag_ids: List[str],
    ns_by_tag_id: Dict[str, str],
) -> Dict[str, Dict[str, Any]]:
    """For each BP that has any matching :TAGGED edge (BP-level or via a
    card), return:
        {bp_id: {
            bp_namespaces: set[str],   # namespaces matched at BP level
            card_namespaces: set[str], # namespaces matched at any card
            matches: [{level, ns, value, card_title?}],
        }}
    """
    if not tag_ids or not neo4j_conn.is_connected():
        return {}
    rows = await neo4j_conn.execute_query(
        """
        MATCH (t:Tag) WHERE t.id IN $ids
        OPTIONAL MATCH (bp:BusinessPlan {platform: $platform})-[:TAGGED]->(t)
        RETURN bp.id AS bp_id, t.id AS tag_id, t.value AS value, 'bp' AS level, NULL AS card_title
        UNION ALL
        MATCH (t:Tag) WHERE t.id IN $ids
        MATCH (c:Card)-[:TAGGED]->(t)
        MATCH (bp:BusinessPlan {platform: $platform})-[:HAS_TAB]->(:Tab)-[:HAS_CARD]->(c)
        RETURN bp.id AS bp_id, t.id AS tag_id, t.value AS value, 'card' AS level, c.title AS card_title
        """,
        {"ids": tag_ids, "platform": PLATFORM},
    )
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        bid = r.get("bp_id")
        if not bid:
            continue
        ns = ns_by_tag_id.get(r["tag_id"]) or "unknown"
        bucket = out.setdefault(
            bid,
            {"bp_namespaces": set(), "card_namespaces": set(), "matches": []},
        )
        if r["level"] == "bp":
            bucket["bp_namespaces"].add(ns)
        else:
            bucket["card_namespaces"].add(ns)
        bucket["matches"].append(
            {
                "level": r["level"],
                "ns": ns,
                "value": r["value"],
                "card_title": r.get("card_title"),
            }
        )
    return out


# ─── Step 1: parse query ────────────────────────────────────────────────


async def _parse_query(query: str) -> Optional[Dict[str, Any]]:
    """Use Kimi to extract structured filters + residual intent."""
    vocab_lines = [f"- {ns}: {', '.join(vals)}" for ns, vals in TAG_NAMESPACES.items()]
    sys_prompt = (
        "You parse investor search queries against a tag vocabulary. "
        "Extract any matching tags into the appropriate namespaces, and "
        "return everything else as the `residual` (used for snippet match).\n\n"
        f"Approved seed vocabulary (master tags include children of these):\n"
        + "\n".join(vocab_lines)
        + "\n\n"
        'Return STRICT JSON: {"tag_filters": {namespace: [values...], ...}, '
        '"residual": "remaining intent"}.\n'
        "Use ONLY namespaces from this list. Values can be any token the user "
        "implies — they will be resolved to master tags by the caller "
        "(synonyms + hierarchy). The residual MUST be a non-empty string."
    )
    user_prompt = f"Query: {query!r}\n\nReturn JSON only."
    parsed = await _call_kimi_json(sys_prompt, user_prompt)
    if not parsed:
        return None
    raw_filters = parsed.get("tag_filters", {})
    clean_filters: Dict[str, List[str]] = {}
    if isinstance(raw_filters, dict):
        for ns, vals in raw_filters.items():
            if ns not in VALID_NAMESPACES or not isinstance(vals, list):
                continue
            clean_filters[ns] = [
                str(v).lower() for v in vals if isinstance(v, str) and v.strip()
            ]
    residual = parsed.get("residual") or query
    return {"tag_filters": clean_filters, "residual": str(residual).strip()}


# ─── Step 7: LLM rerank ─────────────────────────────────────────────────


async def _rerank_with_llm(
    *,
    query: str,
    ordered_scored: List[Dict[str, Any]],
    bp_meta: Dict[str, Dict[str, Any]],
    best_card_per_bp: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    bps_payload = []
    for s in ordered_scored:
        bid = s["bp_id"]
        meta = bp_meta.get(bid, {})
        card = best_card_per_bp.get(bid)
        snippet = ""
        match_card_title = None
        match_card_tab = None
        if card:
            snippet = (card.get("content_md") or "").strip()
            if len(snippet) > 600:
                snippet = snippet[:600] + "…"
            match_card_title = card.get("title")
            match_card_tab = card.get("tab_name")
        bps_payload.append(
            {
                "bp_id": bid,
                "title": meta.get("title") or "(untitled)",
                "entrepreneur": meta.get("entrepreneur_name") or "",
                "company": meta.get("company") or "",
                "industry": meta.get("industry") or "",
                "matched_bp_namespaces": s["matched_bp_namespaces"],
                "matched_card_namespaces": s["matched_card_namespaces"],
                "tag_matches": s["matches"][:8],
                "match_card": (
                    f"{match_card_tab} / {match_card_title}"
                    if match_card_title
                    else None
                ),
                "snippet": snippet,
                "tag_score": round(s["score"], 2),
            }
        )

    sys_prompt = (
        "You are an investment analyst. Rank these BPs by fit to the "
        "investor's query. Score 0-10 (10 = excellent fit). One sentence "
        "rationale per BP, grounded in the tag matches and snippet.\n\n"
        'Return STRICT JSON: {"rankings": [{"bp_id": "...", '
        '"rerank_score": 0-10, "rerank_rationale": "..."}, ...]}.\n'
        "Include EVERY input bp_id."
    )
    user_prompt = (
        f"Query: {query!r}\n\n"
        f"Candidates:\n{json.dumps(bps_payload, indent=2)}\n\n"
        "Return JSON now."
    )
    rerank = await _call_kimi_json(sys_prompt, user_prompt)
    rankings_by_id: Dict[str, Dict[str, Any]] = {}
    if rerank and isinstance(rerank.get("rankings"), list):
        for r in rerank["rankings"]:
            if isinstance(r, dict) and isinstance(r.get("bp_id"), str):
                rankings_by_id[r["bp_id"]] = {
                    "rerank_score": _coerce_score(r.get("rerank_score")),
                    "rerank_rationale": str(r.get("rerank_rationale") or "")[:300],
                }

    out = []
    for s in ordered_scored:
        bid = s["bp_id"]
        out.append(
            _shape_result(
                s,
                bp_meta,
                best_card_per_bp.get(bid),
                rankings_by_id.get(bid),
            )
        )
    out.sort(
        key=lambda r: (
            r["rerank_score"] if r["rerank_score"] is not None else -1,
            r["match_score"],
        ),
        reverse=True,
    )
    return out


def _shape_result(
    scored: Dict[str, Any],
    bp_meta: Dict[str, Dict[str, Any]],
    best_card: Optional[Dict[str, Any]],
    ranking: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    bid = scored["bp_id"]
    meta = bp_meta.get(bid, {})
    return {
        "bp_id": bid,
        "title": meta.get("title"),
        "entrepreneur_name": meta.get("entrepreneur_name"),
        "company": meta.get("company"),
        "industry": meta.get("industry"),
        "match_card_title": (best_card or {}).get("title"),
        "match_card_tab": (best_card or {}).get("tab_name"),
        "match_snippet": ((best_card or {}).get("content_md") or "")[:400],
        "match_score": round(scored["score"], 2),
        "tag_matches": scored.get("matches", [])[:8],
        "matched_bp_namespaces": scored.get("matched_bp_namespaces", []),
        "matched_card_namespaces": scored.get("matched_card_namespaces", []),
        "rerank_score": (ranking or {}).get("rerank_score"),
        "rerank_rationale": (ranking or {}).get("rerank_rationale"),
    }


def _coerce_score(v: Any) -> Optional[int]:
    try:
        return max(0, min(10, int(v)))
    except (TypeError, ValueError):
        return None


# ─── singleton ──────────────────────────────────────────────────────────


_rag_service: Optional[RAGService] = None


def get_rag_service() -> RAGService:
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService()
    return _rag_service
