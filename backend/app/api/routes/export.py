"""
Business Plan export endpoints.

Supports:
- markdown — plain concatenation of all sections + cards
- html     — self-contained HTML document (printable via browser)
"""

from datetime import datetime
from io import BytesIO

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response

from app.agents.neo4j_agent import neo4j_agent

router = APIRouter(prefix="/export", tags=["Export"])


def _render_markdown(bp: dict) -> str:
    parts: list[str] = []
    title = bp.get("title") or "Business Plan"
    company = bp.get("company")
    entrepreneur = bp.get("entrepreneur_name")

    parts.append(f"# {title}\n")
    if company:
        parts.append(f"**Company:** {company}\n")
    if entrepreneur:
        parts.append(f"**Entrepreneur:** {entrepreneur}\n")
    parts.append(f"*Exported {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}*\n")
    parts.append("\n---\n")

    for tab in bp.get("tabs", []):
        parts.append(f"\n## {tab.get('name', tab.get('slug', ''))}\n")
        cards = tab.get("cards", [])
        if not cards:
            parts.append("\n*No content.*\n")
            continue
        for card in cards:
            parts.append(f"\n### {card.get('title', '')}\n")
            content = card.get("content_md") or ""
            parts.append(content.rstrip() + "\n")

    return "\n".join(parts)


_HTML_CSS = """
  body { font-family: -apple-system, 'Segoe UI', system-ui, sans-serif;
         line-height: 1.6; color: #1f2937; max-width: 860px;
         margin: 2rem auto; padding: 0 1.5rem; }
  h1 { font-size: 2.25rem; border-bottom: 2px solid #e5e7eb; padding-bottom: .5rem; }
  h2 { font-size: 1.5rem; margin-top: 2.5rem;
       border-bottom: 1px solid #e5e7eb; padding-bottom: .3rem; color: #111827; }
  h3 { font-size: 1.15rem; color: #374151; margin-top: 1.75rem; }
  pre { background: #f3f4f6; padding: .75rem; border-radius: .5rem; overflow-x: auto; }
  code { font-family: 'SF Mono', Monaco, monospace; font-size: .9em; }
  table { border-collapse: collapse; margin: 1rem 0; }
  th, td { border: 1px solid #d1d5db; padding: .5rem .75rem; }
  th { background: #f9fafb; }
  blockquote { border-left: 4px solid #3b82f6; margin-left: 0; padding-left: 1rem; color: #4b5563; }
  hr { border: 0; border-top: 1px solid #e5e7eb; margin: 2rem 0; }
  .meta { color: #6b7280; font-size: .9rem; margin-bottom: 2rem; }
  @media print { body { margin: 0; max-width: none; } h2 { page-break-before: always; } h2:first-of-type { page-break-before: auto; } }
"""


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _render_html(bp: dict) -> str:
    try:
        import markdown as md_lib
        html_body_parts = []
        title = bp.get("title") or "Business Plan"
        html_body_parts.append(f"<h1>{_escape_html(title)}</h1>")
        meta_lines = []
        if bp.get("company"):
            meta_lines.append(f"<strong>Company:</strong> {_escape_html(bp['company'])}")
        if bp.get("entrepreneur_name"):
            meta_lines.append(f"<strong>Entrepreneur:</strong> {_escape_html(bp['entrepreneur_name'])}")
        meta_lines.append(f"<em>Exported {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}</em>")
        html_body_parts.append('<div class="meta">' + "<br>".join(meta_lines) + "</div>")

        for tab in bp.get("tabs", []):
            html_body_parts.append(f"<h2>{_escape_html(tab.get('name', ''))}</h2>")
            cards = tab.get("cards", [])
            if not cards:
                html_body_parts.append("<p><em>No content.</em></p>")
                continue
            for card in cards:
                html_body_parts.append(f"<h3>{_escape_html(card.get('title', ''))}</h3>")
                content_md = card.get("content_md") or ""
                rendered = md_lib.markdown(
                    content_md, extensions=["tables", "fenced_code", "sane_lists"]
                )
                html_body_parts.append(rendered)
        body = "\n".join(html_body_parts)
    except ImportError:
        # Fallback: wrap plain markdown in <pre>
        body = f"<pre>{_escape_html(_render_markdown(bp))}</pre>"

    safe_title = _escape_html(bp.get("title") or "Business Plan")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{safe_title}</title>
<style>{_HTML_CSS}</style>
</head>
<body>
{body}
</body>
</html>
"""


@router.get("/business-plan/{bp_id}")
async def export_business_plan(bp_id: str, format: str = "markdown"):
    """Export a business plan in markdown or html format."""
    if not neo4j_agent.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neo4j database is not available",
        )

    bp = await neo4j_agent.get_bp_structure(bp_id)
    if not bp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Business plan not found"
        )

    safe_name = (bp.get("title") or "business-plan").replace("/", "-").replace(" ", "_")

    fmt = format.lower()
    if fmt in ("md", "markdown"):
        content = _render_markdown(bp)
        return Response(
            content=content,
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}.md"'
            },
        )
    if fmt == "html":
        content = _render_html(bp)
        return Response(
            content=content,
            media_type="text/html",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}.html"'
            },
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported format: {format}. Use 'markdown' or 'html'.",
    )


# ---------------------------------------------------------------------------
# Investor Pack (Excel + Word + PDF) — async via orchestrator
# ---------------------------------------------------------------------------

@router.post("/business-plan/{bp_id}/investor-pack", status_code=status.HTTP_202_ACCEPTED)
async def generate_investor_pack(bp_id: str, entrepreneur_id: str | None = None):
    """Kick off an Investor Pack generation (Excel + Word + PDF) for this BP.

    Returns immediately with a `job_id`; the three renderers run in the
    background. Progress is streamed via the WebSocket (event_type
    `export_status`, entity_id = bp_id). Final artifacts land in the Data
    Room under `/Exports/{YYYY-MM-DD_HH-MM}/`.
    """
    bp = await neo4j_agent.get_bp_structure(bp_id)
    if not bp:
        raise HTTPException(status_code=404, detail="Business plan not found")

    from app.services.bp_export_service import enqueue_investor_pack
    job = enqueue_investor_pack(bp_id=bp_id, entrepreneur_id=entrepreneur_id)
    return {"job_id": job.job_id, "bp_id": bp_id, "status": job.status}


@router.get("/jobs/{job_id}")
async def get_export_job(job_id: str):
    """Fetch the current state of an export job."""
    from app.services.bp_export_service import get_job
    job = await get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    return job.as_dict()


@router.get("/business-plan/{bp_id}/last-export")
async def get_last_export(bp_id: str):
    """Return the last-export timestamp + folder + current BP updated_at.

    Frontend uses this to render the "last generated · stale" indicator.
    """
    info = await neo4j_agent.get_last_export(bp_id)
    if info is None:
        raise HTTPException(status_code=404, detail="Business plan not found")
    return info


@router.get("/business-plan/{bp_id}/investor-pack/jobs")
async def list_bp_export_jobs(bp_id: str):
    """Debug / history helper — returns all jobs we know about for this BP."""
    from app.services.bp_export_service import list_jobs_for_bp
    return {"jobs": [j.as_dict() for j in await list_jobs_for_bp(bp_id)]}


@router.get("/investor-pack/template-info")
async def template_info():
    """Health check for the Excel template + PDF renderers."""
    from app.services.bp_export_service import renderer_health
    return renderer_health()
