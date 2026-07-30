"""
Data Room tools for the BP Deep Agent.

These wrap the DataRoomService and let the agent:
- See what's in the data room (files + summaries inline, in one call)
- Save research/analysis as files in the data room (NOT in BP sections)
- Update existing files (regenerates summary)
- Read full file content when summaries aren't enough
- Create folders to organize content
"""

import json
import logging
from typing import Optional, List

from langchain_core.tools import tool

from app.services.data_room_service import get_data_room_service

logger = logging.getLogger(__name__)


def _make_data_room_tools(bp_id: str):
    """Create LangChain tools bound to a specific BP's data room."""

    svc = get_data_room_service()

    @tool
    async def list_data_room(folder_path: str = "/") -> str:
        """List all folders and files in the data room (or a specific folder).

        Returns each file's name, path, type, source, and markdown summary INLINE —
        you get full context in one call. Use this BEFORE deciding to read a full file.

        Args:
            folder_path: Folder to list. Defaults to "/" (root).
        """
        try:
            result = await svc.list_data_room(bp_id, folder_path)

            lines = [f"# Data Room — {result['folder_path']}"]
            folders = result.get("folders") or []
            files = result.get("files") or []

            if folders:
                lines.append("\n## Folders")
                for f in folders:
                    lines.append(f"- 📁 {f['name']} (path: {f['path']})")

            if files:
                lines.append("\n## Files")
                for f in files:
                    summary = f.get("summary") or "(no summary)"
                    src = f.get("source", "?")
                    sz = f.get("file_size", 0)
                    lines.append(
                        f"\n### 📄 {f['name']} `{f['path']}`\n"
                        f"- Type: {f.get('file_type', '?')}, Size: {sz} bytes, Source: {src}\n"
                        f"- **Summary**:\n{summary}"
                    )

            if not folders and not files:
                lines.append("\n*(empty)*")

            return "\n".join(lines)
        except Exception as e:
            return f"Error listing data room: {e}"

    @tool
    async def save_to_data_room(
        filename: str,
        content: str,
        summary: str,
        folder_path: str = "/",
    ) -> str:
        """Save a research output, analysis, or supporting document to the data room.

        USE THIS for: jurisdiction analysis, market research, competitor profiles,
        financial models, supporting calculations, anything that's NOT polished
        narrative for a BP section.

        Do NOT use write_file/edit_file for these — they belong in the data room.

        Args:
            filename: File name (e.g., "jurisdiction_analysis.md"). Auto-adds .md if no extension.
            content: Full markdown content.
            summary: Brief 2-4 sentence summary of what's in the file.
            folder_path: Folder to put it in. Defaults to "/" (root). Folder must exist.
        """
        try:
            result = await svc.save_text_file(
                bp_id=bp_id,
                filename=filename,
                content=content,
                parent_path=folder_path,
                summary=summary,
                created_by="agent:bp-agent",
            )
            return f"Saved to data room: {result['path']} ({result['file_size']} bytes)"
        except ValueError as e:
            return f"Error: {e}"
        except Exception as e:
            return f"Failed to save: {e}"

    @tool
    async def update_data_room_file(
        file_path: str,
        new_content: str,
        new_summary: str,
    ) -> str:
        """Update an existing file in the data room with new content.

        Regenerates the summary (the old one is replaced).
        Use this when you need to revise a research output or analysis.

        Args:
            file_path: Full path to the file (e.g., "/research/jurisdictions.md").
            new_content: The complete new content (replaces the old).
            new_summary: New 2-4 sentence summary describing the updated content.
        """
        try:
            result = await svc.update_file(
                bp_id=bp_id,
                file_path=file_path,
                new_content=new_content.encode("utf-8"),
                new_summary=new_summary,
            )
            return f"Updated {file_path} (summary regenerated)"
        except FileNotFoundError as e:
            return f"Error: {e}"
        except Exception as e:
            return f"Failed to update: {e}"

    @tool
    async def read_data_room_file(file_path: str) -> str:
        """Read the FULL extracted content of a file in the data room.

        For binary files (PDF/DOCX/XLSX/PPTX), this runs extraction and returns text.
        For text files (md/txt/json/csv), returns the raw content.

        Use sparingly — prefer the summaries from list_data_room first.
        Only call this when you need the full document for deep analysis.

        Args:
            file_path: Full path to the file (e.g., "/research/market_report.pdf").
        """
        try:
            result = await svc.read_file_content(bp_id, file_path)
            content = result.get("content")
            if isinstance(content, dict):
                content = json.dumps(content, indent=2, default=str)
            elif content is None:
                err = result.get("error", "unknown")
                return f"Could not extract content: {err}"
            # Cap to avoid blowing context
            if isinstance(content, str) and len(content) > 8000:
                content = content[:8000] + f"\n\n... (truncated, full file is {len(content)} chars)"
            return f"# {result['name']} (full content)\n\n{content}"
        except FileNotFoundError as e:
            return f"Error: {e}"
        except Exception as e:
            return f"Failed to read: {e}"

    @tool
    async def create_data_room_folder(
        name: str,
        parent_path: str = "/",
    ) -> str:
        """Create a folder in the data room to organize files.

        Args:
            name: Folder name (e.g., "Market Research").
            parent_path: Where to create it. Defaults to "/" (root).
        """
        try:
            result = await svc.create_folder(
                bp_id=bp_id, name=name, parent_path=parent_path,
                created_by="agent:bp-agent",
            )
            if result.get("already_existed"):
                return f"Folder already exists at {result['path']}"
            return f"Created folder {result['path']}"
        except ValueError as e:
            return f"Error: {e}"
        except Exception as e:
            return f"Failed: {e}"

    @tool
    async def search_data_room(query: str, top_k: int = 5) -> str:
        """Semantically search INSIDE the data room's documents.

        Finds the most relevant passages across ALL uploaded/generated files
        (PDFs, Word docs, spreadsheets, notes) — use this instead of reading
        whole files when you need specific facts: numbers, clauses, claims,
        market data. Complements `read_data_room_file`, which is capped and
        needs an exact path.

        Args:
            query: What you're looking for, phrased naturally
                   (e.g. "customer churn assumptions", "founder equity split").
            top_k: How many passages to return (default 5).
        """
        try:
            from app.services.file_rag_service import search_file_chunks

            hits = await search_file_chunks(bp_id, query, top_k=top_k)
            if not hits:
                return (
                    "No matching passages found. The data room may be empty, "
                    "or files may still be indexing — try list_data_room or "
                    "read_data_room_file instead."
                )
            parts = []
            for h in hits:
                parts.append(
                    f"### {h['file_name']} (path: {h['file_path']}, "
                    f"relevance {h['score']:.2f})\n{h['text']}"
                )
            return "\n\n---\n\n".join(parts)
        except Exception as e:
            return f"Search failed: {e}"

    return [
        list_data_room,
        save_to_data_room,
        update_data_room_file,
        read_data_room_file,
        create_data_room_folder,
        search_data_room,
    ]
