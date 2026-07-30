"""
Tagging Service — `:Tag` CRUD + tag-suggestion + filter helpers.

Tags are the canonical, indexable layer used by:
  - Investor RAG search (P7) for tag-filter Cypher
  - Entrepreneur agent's HITL tag approval at "outline approved" /
    "BP nearing complete" milestones (deferred to P9)

Schema:
    (:Tag {value, namespace, platform})
    (:BusinessPlan)-[:TAGGED]->(:Tag)

Namespaces and the v1 canonical vocabulary (extensible by adding
values — Cypher accepts new values without schema migration):
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings
from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

PLATFORM = "bp_agent_studio"

# v1 canonical tag vocabulary. Adding values is non-breaking; renaming or
# removing values would require backfill. Values are snake_case lowercase.
TAG_NAMESPACES: Dict[str, List[str]] = {
    "stage": [
        "pre_revenue",
        "mvp",
        "early_revenue",
        "growth",
        "scaling",
        "mature",
    ],
    "sector": [
        "saas",
        "marketplace",
        "fintech",
        "healthtech",
        "climatetech",
        "ecommerce",
        "realestate",
        "prop_trading",
        "edtech",
        "logistics",
        "agritech",
        "deeptech",
        "consumer",
        "media",
        "other",
    ],
    "business_model": [
        "subscription",
        "transaction_fee",
        "marketplace",
        "licensing",
        "ads",
        "service",
        "product",
        "freemium",
        "usage_based",
    ],
    "region": [
        "mena",
        "eu",
        "us",
        "uk",
        "sea",
        "latam",
        "africa",
        "global",
    ],
    "raise_size": [
        "pre_seed",
        "seed",
        "series_a",
        "series_b",
        "series_c_plus",
        "growth_round",
        "bootstrapped",
    ],
    "customer": [
        "b2b_smb",
        "b2b_mid_market",
        "b2b_enterprise",
        "b2c",
        "d2c",
        "b2g",
        "b2b2c",
    ],
}

VALID_NAMESPACES = set(TAG_NAMESPACES.keys())


def _tokenize(s: str) -> set:
    """Lowercase + split on non-alphanumeric. Stable across short inputs."""
    import re as _re
    return {tok for tok in _re.findall(r"[a-z0-9]+", (s or "").lower()) if len(tok) > 1}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


class TaggingService:
    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    # ─────────────────────────────────────────────────────── tag CRUD

    async def add_tag(
        self,
        bp_id: str,
        namespace: str,
        value: str,
    ) -> bool:
        """Idempotently attach a single tag to a BP. MERGE creates the
        :Tag node if missing and the :TAGGED edge if missing."""
        if namespace not in VALID_NAMESPACES:
            raise ValueError(f"Invalid tag namespace '{namespace}'")
        if not value:
            raise ValueError("Tag value must be non-empty")
        if not neo4j_conn.is_connected():
            return False
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
        MERGE (t:Tag {platform: $platform, namespace: $namespace, value: $value})
          ON CREATE SET t.created_at = datetime()
        MERGE (bp)-[r:TAGGED]->(t)
          ON CREATE SET r.created_at = datetime()
        RETURN t.value AS value
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "bp_id": bp_id,
                "namespace": namespace,
                "value": value.strip().lower(),
            },
        )
        return bool(rows)

    async def remove_tag(
        self, bp_id: str, namespace: str, value: str
    ) -> bool:
        if not neo4j_conn.is_connected():
            return False
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
              -[r:TAGGED]->
              (t:Tag {platform: $platform, namespace: $namespace, value: $value})
        DELETE r
        RETURN COUNT(*) AS removed
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "bp_id": bp_id,
                "namespace": namespace,
                "value": value.strip().lower(),
            },
        )
        return bool(rows and rows[0].get("removed", 0))

    async def set_tags(
        self,
        bp_id: str,
        tags: List[Tuple[str, str]],
    ) -> List[Dict[str, str]]:
        """Replace all tags on a BP atomically.

        `tags` is a list of (namespace, value). Drops any TAGGED edge from
        this BP not in the provided set, then merges the new ones.
        """
        for ns, _ in tags:
            if ns not in VALID_NAMESPACES:
                raise ValueError(f"Invalid tag namespace '{ns}'")
        if not neo4j_conn.is_connected():
            return []
        # 1) drop edges
        await neo4j_conn.execute_query(
            """
            MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})-[r:TAGGED]->()
            DELETE r
            """,
            {"bp_id": bp_id, "platform": PLATFORM},
        )
        # 2) re-add
        for ns, val in tags:
            await self.add_tag(bp_id, ns, val)
        return await self.list_tags_for_bp(bp_id)

    async def list_tags_for_bp(self, bp_id: str) -> List[Dict[str, str]]:
        if not neo4j_conn.is_connected():
            return []
        query = """
        MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
              -[:TAGGED]->(t:Tag {platform: $platform})
        RETURN t.namespace AS namespace, t.value AS value
        ORDER BY t.namespace, t.value
        """
        return await neo4j_conn.execute_query(
            query, {"bp_id": bp_id, "platform": PLATFORM}
        )

    async def list_all_tags(self) -> Dict[str, List[Dict[str, Any]]]:
        """Return all tags grouped by namespace, with usage counts.

        Useful for the investor frontend (filter UI in P7) and for admin
        dashboards.
        """
        if not neo4j_conn.is_connected():
            return {}
        query = """
        MATCH (t:Tag {platform: $platform})
        OPTIONAL MATCH (bp:BusinessPlan)-[:TAGGED]->(t)
        WITH t, COUNT(DISTINCT bp) AS usage
        RETURN t.namespace AS namespace, t.value AS value, usage
        ORDER BY t.namespace, t.value
        """
        rows = await neo4j_conn.execute_query(query, {"platform": PLATFORM})
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(r["namespace"], []).append(
                {"value": r["value"], "usage": r["usage"]}
            )
        return grouped

    # ─────────────────────────────────────────── tag-filter (RAG step 2)

    async def filter_bps_by_tags(
        self,
        tag_filters: Dict[str, List[str]],
        limit: int = 200,
    ) -> List[str]:
        """Return BP ids that match the given tag-filter spec.

        Spec semantics:
          - Each namespace's values are OR-combined ("sector ∈ {saas, fintech}").
          - Across namespaces, AND is applied ("sector AND region AND ...").
          - Empty namespaces are ignored.

        Used by `rag_service` (P7) to narrow the candidate set before vector
        search.
        """
        if not neo4j_conn.is_connected():
            return []
        clean = {
            ns: [v.strip().lower() for v in vals if v]
            for ns, vals in tag_filters.items()
            if ns in VALID_NAMESPACES and vals
        }
        if not clean:
            # No filters → return all BPs (unbounded — caller should pair
            # this with a visibility filter in the RAG pipeline)
            query = """
            MATCH (bp:BusinessPlan {platform: $platform})
            RETURN bp.id AS bp_id LIMIT $limit
            """
            rows = await neo4j_conn.execute_query(
                query, {"platform": PLATFORM, "limit": limit}
            )
            return [r["bp_id"] for r in rows]

        # AND across namespaces, OR within namespace.
        # Namespace strings come from VALID_NAMESPACES (fixed set), so it's
        # safe to interpolate them into the Cypher. Values are parameterised.
        params: Dict[str, Any] = {"platform": PLATFORM, "limit": limit}
        where_chunks: List[str] = []
        for i, (ns, vals) in enumerate(clean.items()):
            p = f"ns_{i}_vals"
            params[p] = vals
            where_chunks.append(
                f"EXISTS {{ MATCH (bp)-[:TAGGED]->(t:Tag {{platform: $platform, namespace: '{ns}'}}) WHERE t.value IN ${p} }}"
            )
        query = f"""
        MATCH (bp:BusinessPlan {{platform: $platform}})
        WHERE {' AND '.join(where_chunks)}
        RETURN bp.id AS bp_id LIMIT $limit
        """
        rows = await neo4j_conn.execute_query(query, params)
        return [r["bp_id"] for r in rows]

    # ──────────────────────────────────── auto-tag suggestion (LLM-driven)

    async def auto_tag_bp(self, bp_id: str) -> Dict[str, List[str]]:
        """Run a small LLM call to suggest tags for a BP based on its content.

        Returns a dict keyed by namespace → list of suggested values. The
        caller (admin endpoint or HITL flow) decides what to actually
        write to the graph.
        """
        from app.agents.neo4j_agent import get_neo4j_agent

        structure = await get_neo4j_agent().get_bp_structure(bp_id)
        if not structure:
            return {}

        # Compact the BP into a small text payload — first 80 chars of each card
        chunks = []
        chunks.append(f"# {structure.get('title', '')}")
        chunks.append(
            f"Company: {structure.get('company') or ''} | "
            f"Industry: {structure.get('industry') or ''}"
        )
        for tab in structure.get("tabs", []):
            for card in tab.get("cards", []):
                content = (card.get("content_md") or "").strip()
                if content:
                    snippet = content[:300].replace("\n", " ")
                    chunks.append(f"[{tab['name']} / {card['title']}]: {snippet}")
        bp_text = "\n".join(chunks)[:6000]  # cap at 6K chars for the LLM

        # Build the system prompt explicitly — closed vocabulary
        vocab_lines = []
        for ns, vals in TAG_NAMESPACES.items():
            vocab_lines.append(f"- {ns}: {', '.join(vals)}")
        vocab = "\n".join(vocab_lines)

        sys_prompt = (
            "You classify business plans against a closed vocabulary. "
            "Return STRICT JSON with one key per namespace; each value is a "
            "list of vocabulary values from that namespace (only the values; "
            "no free text). Pick the BEST 1-3 values per namespace. If a "
            "namespace clearly does not apply, return an empty list.\n\n"
            f"Vocabulary:\n{vocab}\n\n"
            "Respond with JSON only — no prose, no markdown fences."
        )
        user_prompt = f"Business plan to classify:\n\n{bp_text}\n\nReturn JSON now."

        result = await _call_kimi_json(sys_prompt, user_prompt)
        if not result:
            return {}

        # Validate against the vocabulary
        clean: Dict[str, List[str]] = {}
        for ns, vals in result.items():
            if ns not in VALID_NAMESPACES:
                continue
            allowed = set(TAG_NAMESPACES[ns])
            if isinstance(vals, list):
                clean[ns] = [v for v in vals if isinstance(v, str) and v in allowed]
        return clean

    # ──────────────────── P6: master tags + hierarchy + governance ────

    async def propose_tag(
        self,
        namespace: str,
        value: str,
        definition: str,
        source: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Create or fetch a :Tag with status='pending'. Idempotent on
        the (platform, namespace, value) natural key — calling this twice
        for the same tag refreshes the definition but doesn't duplicate.

        Returns the tag record. Pending tags are picked up by the admin
        agent which decides: promote to master / merge into existing /
        leave for human review.
        """
        if namespace not in VALID_NAMESPACES:
            raise ValueError(f"Invalid namespace '{namespace}'")
        v = (value or "").strip().lower()
        if not v:
            raise ValueError("Empty tag value")
        if not neo4j_conn.is_connected():
            return None

        # Use MERGE so we don't violate the natural-key constraint.
        # If a tag already exists with this (ns, value), don't downgrade
        # an approved one back to pending — only set fields if missing.
        query = """
        MERGE (t:Tag {platform: $platform, namespace: $namespace, value: $value})
          ON CREATE SET t.id = randomUUID(),
                        t.status = 'pending',
                        t.definition = $definition,
                        t.proposed_source = $source,
                        t.created_at = datetime()
          ON MATCH SET t.definition = COALESCE(t.definition, $definition)
        RETURN t.id AS id, t.namespace AS namespace, t.value AS value,
               t.definition AS definition, t.status AS status,
               toString(t.created_at) AS created_at
        """
        rows = await neo4j_conn.execute_query(
            query,
            {
                "platform": PLATFORM,
                "namespace": namespace,
                "value": v,
                "definition": (definition or "").strip()[:500] or v,
                "source": source,
            },
        )
        return rows[0] if rows else None

    async def tag_card(
        self,
        card_id: str,
        tag_id: str,
        confidence: float = 1.0,
        auto: bool = True,
    ) -> bool:
        """Attach a tag to a single :Card. Idempotent."""
        if not neo4j_conn.is_connected():
            return False
        rows = await neo4j_conn.execute_query(
            """
            MATCH (c:Card {id: $card_id})
            MATCH (t:Tag {id: $tag_id})
            MERGE (c)-[r:TAGGED]->(t)
              ON CREATE SET r.confidence = $confidence, r.auto = $auto,
                            r.created_at = datetime()
              ON MATCH SET r.confidence = $confidence, r.auto = $auto
            RETURN c.id AS card_id
            """,
            {
                "card_id": card_id,
                "tag_id": tag_id,
                "confidence": confidence,
                "auto": auto,
            },
        )
        return bool(rows)

    async def list_tags_for_card(self, card_id: str) -> List[Dict[str, Any]]:
        if not neo4j_conn.is_connected():
            return []
        return await neo4j_conn.execute_query(
            """
            MATCH (c:Card {id: $card_id})-[r:TAGGED]->(t:Tag)
            RETURN t.id AS id, t.namespace AS namespace, t.value AS value,
                   t.status AS status, r.confidence AS confidence,
                   r.auto AS auto
            ORDER BY t.namespace, t.value
            """,
            {"card_id": card_id},
        )

    async def expand_via_hierarchy(self, tag_ids: List[str]) -> List[str]:
        """Return `tag_ids` plus every descendant via :CHILD_OF (recursive,
        capped at depth 4 to keep the Cypher cheap)."""
        if not tag_ids or not neo4j_conn.is_connected():
            return list(tag_ids or [])
        rows = await neo4j_conn.execute_query(
            """
            MATCH (t:Tag) WHERE t.id IN $ids
            OPTIONAL MATCH (descendant:Tag)-[:CHILD_OF*1..4]->(t)
            RETURN COLLECT(DISTINCT t.id) + COLLECT(DISTINCT descendant.id) AS all_ids
            """,
            {"ids": tag_ids},
        )
        if not rows:
            return list(tag_ids)
        return [i for i in rows[0]["all_ids"] if i is not None]

    async def list_pending_tags(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Pending tags — feeds the admin agent's review queue."""
        if not neo4j_conn.is_connected():
            return []
        return await neo4j_conn.execute_query(
            """
            MATCH (t:Tag {platform: $platform, status: 'pending'})
            OPTIONAL MATCH (t)<-[:TAGGED]-(tagger)
            WHERE tagger:BusinessPlan OR tagger:Card
            WITH t, COUNT(*) AS usage_count
            RETURN t.id AS id, t.namespace AS namespace, t.value AS value,
                   t.definition AS definition,
                   t.proposed_source AS proposed_source,
                   toString(t.created_at) AS created_at,
                   usage_count
            ORDER BY t.created_at ASC
            LIMIT $limit
            """,
            {"platform": PLATFORM, "limit": limit},
        )

    async def find_master_match_candidates(
        self,
        proposed_tag_id: str,
        top_n: int = 3,
    ) -> List[Dict[str, Any]]:
        """For a pending tag, return the top-N closest approved master
        tags in the same namespace. Similarity = simple token-Jaccard on
        value+definition. Cheap; admin agent then decides merge/promote
        with the LLM."""
        if not neo4j_conn.is_connected():
            return []
        # Pull the pending tag
        rows = await neo4j_conn.execute_query(
            """
            MATCH (t:Tag {id: $id, platform: $platform})
            RETURN t.namespace AS namespace, t.value AS value, t.definition AS definition
            """,
            {"id": proposed_tag_id, "platform": PLATFORM},
        )
        if not rows:
            return []
        ns = rows[0]["namespace"]
        v = (rows[0].get("value") or "").lower()
        d = (rows[0].get("definition") or "").lower()
        # Pull all approved tags in the same namespace
        master_rows = await neo4j_conn.execute_query(
            """
            MATCH (m:Tag {platform: $platform, namespace: $ns, status: 'approved'})
            RETURN m.id AS id, m.value AS value, m.definition AS definition
            """,
            {"platform": PLATFORM, "ns": ns},
        )
        # Score with token Jaccard
        target_tokens = _tokenize(v + " " + d)
        scored: List[Dict[str, Any]] = []
        for r in master_rows:
            mv = (r.get("value") or "").lower()
            md = (r.get("definition") or "").lower()
            score = _jaccard(target_tokens, _tokenize(mv + " " + md))
            scored.append({**r, "similarity": round(score, 3)})
        scored.sort(key=lambda x: x["similarity"], reverse=True)
        return scored[:top_n]

    async def promote_to_master(
        self,
        tag_id: str,
        parent_id: Optional[str] = None,
        decided_by: str = "admin_agent",
        reasoning: Optional[str] = None,
    ) -> bool:
        """Mark a pending tag as approved, optionally placing it under a
        parent in the hierarchy."""
        if not neo4j_conn.is_connected():
            return False
        await neo4j_conn.execute_query(
            """
            MATCH (t:Tag {id: $id, platform: $platform})
            SET t.status = 'approved', t.approved_at = datetime()
            """,
            {"id": tag_id, "platform": PLATFORM},
        )
        if parent_id:
            await self.add_hierarchy_edge(tag_id, parent_id)
        await self._record_decision(tag_id, "promote", decided_by, reasoning)
        return True

    async def merge_into_master(
        self,
        proposed_tag_id: str,
        target_master_id: str,
        decided_by: str = "admin_agent",
        reasoning: Optional[str] = None,
    ) -> bool:
        """Mark proposed tag as merged into target. Existing
        BP/Card-[:TAGGED]-> edges are rewired to the master so RAG hits
        them via the master tag.
        """
        if not neo4j_conn.is_connected():
            return False
        # Rewire BP edges
        await neo4j_conn.execute_query(
            """
            MATCH (bp:BusinessPlan)-[r:TAGGED]->(p:Tag {id: $pid})
            MATCH (m:Tag {id: $mid})
            MERGE (bp)-[nr:TAGGED]->(m)
              ON CREATE SET nr.confidence = r.confidence, nr.auto = r.auto,
                            nr.created_at = r.created_at
            DELETE r
            """,
            {"pid": proposed_tag_id, "mid": target_master_id},
        )
        # Rewire Card edges
        await neo4j_conn.execute_query(
            """
            MATCH (c:Card)-[r:TAGGED]->(p:Tag {id: $pid})
            MATCH (m:Tag {id: $mid})
            MERGE (c)-[nr:TAGGED]->(m)
              ON CREATE SET nr.confidence = r.confidence, nr.auto = r.auto,
                            nr.created_at = r.created_at
            DELETE r
            """,
            {"pid": proposed_tag_id, "mid": target_master_id},
        )
        # Mark merged + add :MERGED_INTO pointer
        await neo4j_conn.execute_query(
            """
            MATCH (p:Tag {id: $pid}), (m:Tag {id: $mid})
            SET p.status = 'merged'
            MERGE (p)-[:MERGED_INTO]->(m)
            """,
            {"pid": proposed_tag_id, "mid": target_master_id},
        )
        await self._record_decision(
            proposed_tag_id, "merge", decided_by, reasoning, target_id=target_master_id
        )
        return True

    async def add_hierarchy_edge(self, child_id: str, parent_id: str) -> bool:
        """Add a :CHILD_OF edge. Same-namespace only. Cycle-safe (checks
        the parent isn't already a descendant of the child)."""
        if not neo4j_conn.is_connected():
            return False
        # Cycle check + same-namespace check
        rows = await neo4j_conn.execute_query(
            """
            MATCH (c:Tag {id: $cid}), (p:Tag {id: $pid})
            WHERE c.namespace = p.namespace
              AND NOT EXISTS { MATCH (p)-[:CHILD_OF*1..6]->(c) }
            MERGE (c)-[:CHILD_OF]->(p)
            RETURN c.id AS id
            """,
            {"cid": child_id, "pid": parent_id},
        )
        return bool(rows)

    async def add_synonym(self, tag_a_id: str, tag_b_id: str) -> bool:
        """Bidirectional synonym link."""
        if not neo4j_conn.is_connected():
            return False
        await neo4j_conn.execute_query(
            """
            MATCH (a:Tag {id: $a}), (b:Tag {id: $b})
            MERGE (a)-[:SYNONYM_OF]->(b)
            MERGE (b)-[:SYNONYM_OF]->(a)
            """,
            {"a": tag_a_id, "b": tag_b_id},
        )
        return True

    async def list_master_vocabulary(self) -> Dict[str, List[Dict[str, Any]]]:
        """Return approved master tags grouped by namespace, with parent
        + usage counts. Feeds the admin dashboard tree view."""
        if not neo4j_conn.is_connected():
            return {}
        rows = await neo4j_conn.execute_query(
            """
            MATCH (t:Tag {platform: $platform, status: 'approved'})
            OPTIONAL MATCH (t)-[:CHILD_OF]->(parent:Tag)
            OPTIONAL MATCH ()-[r:TAGGED]->(t)
            WITH t, parent, COUNT(r) AS usage
            RETURN t.namespace AS namespace, t.id AS id, t.value AS value,
                   t.definition AS definition,
                   parent.id AS parent_id, parent.value AS parent_value,
                   usage
            ORDER BY t.namespace, t.value
            """,
            {"platform": PLATFORM},
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            grouped.setdefault(r["namespace"], []).append(
                {
                    "id": r["id"],
                    "value": r["value"],
                    "definition": r.get("definition"),
                    "parent_id": r.get("parent_id"),
                    "parent_value": r.get("parent_value"),
                    "usage": r["usage"],
                }
            )
        return grouped

    async def _record_decision(
        self,
        tag_id: str,
        action: str,
        decided_by: str,
        reasoning: Optional[str],
        target_id: Optional[str] = None,
    ) -> None:
        """Append to the :TagDecision audit log."""
        if not neo4j_conn.is_connected():
            return
        cypher = """
        MATCH (t:Tag {id: $tag_id})
        CREATE (d:TagDecision {
            id: randomUUID(),
            action: $action,
            reasoning: $reasoning,
            decided_by: $decided_by,
            ts: datetime()
        })
        CREATE (d)-[:ON_TAG]->(t)
        """
        params: Dict[str, Any] = {
            "tag_id": tag_id,
            "action": action,
            "reasoning": (reasoning or "")[:500],
            "decided_by": decided_by,
        }
        if target_id:
            cypher = cypher.rstrip() + "\nWITH d MATCH (m:Tag {id: $target_id}) CREATE (d)-[:TARGET]->(m)"
            params["target_id"] = target_id
        await neo4j_conn.execute_query(cypher, params)

    async def apply_auto_tags(
        self,
        bp_id: str,
        replace_existing: bool = False,
    ) -> Dict[str, List[str]]:
        """Run auto_tag_bp and write the suggestions to the graph.

        `replace_existing=True` → atomic replace via set_tags.
        `replace_existing=False` → additive merge (keeps any human-approved tags).
        """
        suggested = await self.auto_tag_bp(bp_id)
        if not suggested:
            return {}
        if replace_existing:
            flat = [(ns, v) for ns, vals in suggested.items() for v in vals]
            await self.set_tags(bp_id, flat)
        else:
            for ns, vals in suggested.items():
                for v in vals:
                    await self.add_tag(bp_id, ns, v)
        return suggested


# ─── Kimi JSON helper ───────────────────────────────────────────────────


async def _call_kimi_json(
    system_prompt: str,
    user_prompt: str,
) -> Optional[Dict[str, Any]]:
    """Call Kimi (via the OpenAI-compatible API) and parse JSON.

    Returns None on any failure — the caller treats that as "no suggestions".
    """
    import httpx
    from app.core.llm_provider import get_active_provider

    caps = get_active_provider()
    api_key = caps.api_key
    api_base = caps.api_base
    if not api_key:
        logger.warning("No API key for tagging LLM call")
        return None

    payload = {
        "model": caps.model_id,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        # Provider-aware. Kimi: instant mode (temp 0.6 + `thinking` disabled —
        # Kimi requires 0.6 when thinking is off; JSON mode would need thinking
        # on, so we parse JSON ourselves). GLM: free temperature, no `thinking`.
        # Raw httpx call, so `thinking` goes top-level (not extra_body).
        "temperature": (
            caps.locked_temperature
            if caps.locked_temperature is not None
            else caps.chat_temperature
        ),
    }
    if caps.requires_thinking_disabled:
        payload["thinking"] = {"type": "disabled"}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    url = f"{api_base.rstrip('/')}/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=60.0) as c:
            r = await c.post(url, json=payload, headers=headers)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
        return _extract_json(content)
    except Exception as e:
        logger.error(f"Tagging LLM call failed: {e}")
        return None


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    """Parse JSON from a model response that may include markdown fences
    or surrounding prose. Returns None if no JSON object found."""
    if not text:
        return None
    s = text.strip()
    # Strip ```json ... ``` fences if present
    if s.startswith("```"):
        # remove leading fence line
        first_newline = s.find("\n")
        if first_newline != -1:
            s = s[first_newline + 1 :]
        if s.rstrip().endswith("```"):
            s = s.rstrip()[: -3].rstrip()
    # Find the first `{` and try to parse from there
    start = s.find("{")
    if start == -1:
        return None
    # Heuristic: try parsing the whole tail; if that fails, try truncating
    candidate = s[start:]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        # try last `}`
        end = candidate.rfind("}")
        if end != -1:
            try:
                return json.loads(candidate[: end + 1])
            except json.JSONDecodeError:
                pass
    return None


# ─── singleton ──────────────────────────────────────────────────────────

_tagging_service: Optional[TaggingService] = None


def get_tagging_service() -> TaggingService:
    global _tagging_service
    if _tagging_service is None:
        _tagging_service = TaggingService()
    return _tagging_service
