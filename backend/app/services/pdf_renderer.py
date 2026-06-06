"""
PDF renderer for business plans.

Primary path: convert a `.docx` (produced by `word_renderer`) into a `.pdf`
using LibreOffice headless. This preserves the narrative document's layout
with the best fidelity and reuses the Word styling.

Fallback path: render the existing HTML export (`export.py::_render_html`)
to PDF via `weasyprint`. Enabled if `soffice` is missing or the conversion
fails. `weasyprint` is a soft-dependency — if unavailable and the primary
path also fails, the caller gets a clear error.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Standard search for the LibreOffice headless binary
_SOFFICE_BIN_CANDIDATES = ["soffice", "libreoffice"]


def _find_soffice() -> Optional[str]:
    for name in _SOFFICE_BIN_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


# ---------------------------------------------------------------------------
# Primary: DOCX → PDF via LibreOffice headless
# ---------------------------------------------------------------------------

def docx_bytes_to_pdf(docx_bytes: bytes, timeout_seconds: int = 120) -> bytes:
    """Convert a Word document to PDF. Returns raw bytes.

    Raises `RuntimeError` with a precise message if both primary + fallback
    paths fail.
    """
    soffice = _find_soffice()
    if soffice:
        try:
            return _soffice_convert(soffice, docx_bytes, timeout_seconds)
        except Exception as e:
            logger.warning(f"soffice conversion failed: {e} — falling back to weasyprint if available")

    # Fallback: weasyprint can't read .docx directly. The caller should use
    # `html_to_pdf` for that path. Surface a clear error here.
    raise RuntimeError(
        "PDF conversion failed: LibreOffice not available or crashed. "
        "Use `html_to_pdf` as the fallback renderer."
    )


def _soffice_convert(soffice_bin: str, docx_bytes: bytes, timeout_seconds: int) -> bytes:
    """Invoke `soffice --headless --convert-to pdf` in a temp directory."""
    with tempfile.TemporaryDirectory(prefix="bp_pdf_") as tmp:
        tmp_path = Path(tmp)
        in_path = tmp_path / "in.docx"
        in_path.write_bytes(docx_bytes)

        # Use a writable user profile dir — LO refuses to run in parallel
        # without this set uniquely per call.
        profile_dir = tmp_path / "lo_profile"

        cmd = [
            soffice_bin,
            "--headless",
            f"-env:UserInstallation=file://{profile_dir}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp_path),
            str(in_path),
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"soffice conversion timed out after {timeout_seconds}s")

        if result.returncode != 0:
            raise RuntimeError(
                f"soffice exit={result.returncode}\n"
                f"stdout: {result.stdout[:500]}\n"
                f"stderr: {result.stderr[:500]}"
            )

        pdf_path = tmp_path / "in.pdf"
        if not pdf_path.exists():
            raise RuntimeError(
                f"soffice completed but no PDF was produced. "
                f"Files in tmp: {[p.name for p in tmp_path.iterdir()]}"
            )

        return pdf_path.read_bytes()


# ---------------------------------------------------------------------------
# Fallback: HTML → PDF via weasyprint
# ---------------------------------------------------------------------------

def html_to_pdf(html: str) -> bytes:
    """Render HTML (the same HTML produced by export.py) to PDF via weasyprint.

    Raises `RuntimeError` if weasyprint isn't installed.
    """
    try:
        from weasyprint import HTML  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "weasyprint is not installed. `pip install weasyprint` to enable "
            "the HTML→PDF fallback, or install LibreOffice to use the primary "
            f"docx→pdf path. Import error: {e}"
        )
    pdf = HTML(string=html).write_pdf()
    if pdf is None:
        raise RuntimeError("weasyprint returned None — conversion failed silently")
    return pdf


# ---------------------------------------------------------------------------
# Top-level convenience: pick the best available path
# ---------------------------------------------------------------------------

def render_bp_pdf(
    docx_bytes: Optional[bytes] = None,
    html: Optional[str] = None,
) -> bytes:
    """Convert whatever we have to PDF, trying the best path first.

    Provide either `docx_bytes` (preferred — best fidelity) or `html`, or
    both (in which case docx wins).
    """
    errors = []
    if docx_bytes is not None:
        try:
            return docx_bytes_to_pdf(docx_bytes)
        except Exception as e:
            errors.append(f"docx path: {e}")
    if html is not None:
        try:
            return html_to_pdf(html)
        except Exception as e:
            errors.append(f"html path: {e}")

    raise RuntimeError(
        "No PDF renderer path succeeded. Errors:\n  - "
        + "\n  - ".join(errors or ["no input provided"])
    )


def pdf_renderer_health() -> Dict[str, Any]:
    """Introspection used by the orchestrator & a diagnostic endpoint."""
    soffice = _find_soffice()
    weasy_ok = False
    weasy_err = None
    try:
        import weasyprint  # noqa: F401
        weasy_ok = True
    except Exception as e:
        weasy_err = str(e)
    return {
        "primary": {"ok": bool(soffice), "binary": soffice},
        "fallback": {"ok": weasy_ok, "error": weasy_err},
    }
