"""
Backfill pre-existing :InvestorArtefact files into investor storage.

Transforms have mirrored their output into investor storage as kind='artefact'
since the transform_service change, but artefacts created before that ran only
ever produced an :InvestorArtefact node. For those investors the "My storage"
page is empty even though they have artefacts.

This copies each existing artefact into storage through the SAME call the
transform path uses (`investor_storage_service.upload_file(kind='artefact')`),
so there is no second write path to keep in sync.

Idempotent: an artefact whose filename already exists in that investor's
storage is skipped, so re-running is safe.

    python scripts/backfill_artefacts_to_storage.py            # dry run
    python scripts/backfill_artefacts_to_storage.py --apply    # write
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.neo4j_db import neo4j_conn  # noqa: E402
from app.services.investor_storage_service import (  # noqa: E402
    get_investor_storage_service,
)
from app.services.transform_service import ARTEFACT_ROOT, PLATFORM  # noqa: E402


async def main(apply: bool) -> int:
    await neo4j_conn.connect()
    storage = get_investor_storage_service()

    rows = await neo4j_conn.execute_query(
        """
        MATCH (i:Investor {platform: $platform})-[:HAS_ARTEFACT]->(a:InvestorArtefact)
        RETURN i.id AS investor_id, i.name AS investor_name,
               a.id AS artefact_id, a.filename AS filename,
               a.title AS title, a.mime AS mime
        ORDER BY i.id, a.created_at
        """,
        {"platform": PLATFORM},
    )

    print(f"{len(rows)} artefact(s) found\n")
    copied = skipped = missing = 0

    for r in rows:
        investor_id = r["investor_id"]
        filename = r["filename"]
        path = Path(ARTEFACT_ROOT) / filename

        existing = await storage.list_files(investor_id)
        already = any(f.get("name") == filename for f in existing)

        if already:
            print(f"  SKIP    {r['title']!r} — already in storage")
            skipped += 1
            continue
        if not path.exists():
            # The node outlived its file (manual cleanup, container reset).
            # Nothing to copy; leave the artefact row alone.
            print(f"  MISSING {r['title']!r} — no file at {path.name}")
            missing += 1
            continue

        print(f"  COPY    {r['title']!r} -> {r['investor_name']}'s storage")
        if apply:
            await storage.upload_file(
                investor_id=investor_id,
                filename=filename,
                binary_content=path.read_bytes(),
                kind="artefact",
                source="agent_transform",
                created_by="backfill",
            )
        copied += 1

    verb = "copied" if apply else "would copy"
    print(f"\n{verb} {copied} · skipped {skipped} · missing file {missing}")
    if not apply and copied:
        print("Dry run — re-run with --apply to write.")
    await neo4j_conn.close()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="actually write")
    raise SystemExit(asyncio.run(main(ap.parse_args().apply)))
