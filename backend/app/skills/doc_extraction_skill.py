"""
Document Extraction Skill - Parse and extract data from uploaded documents.

Extracted from data_acquisition_agent.py (_run_doc_mode).
Supports PDF, DOCX, Excel, images (AI vision / OCR), and plain text.
"""

from typing import Any, Dict, List, Optional
import logging
import os
import re
import json
import httpx

from app.skills.base import BaseSkill, SkillResult, Tool, ToolParameter
from app.core.config import settings
from app.agents.base import Document, ExtractedData

logger = logging.getLogger(__name__)

# Patterns for extracting structured data from text
EXTRACTION_PATTERNS = {
    "company_name": [
        r"company[\s:]+([A-Z][a-zA-Z0-9\s]+)",
        r"business[\s:]+([A-Z][a-zA-Z0-9\s]+)",
    ],
    "industry": [
        r"industry[\s:]+(\w+[\s\w]*)",
        r"sector[\s:]+(\w+[\s\w]*)",
    ],
    "funding": [
        r"funding[\s:]+\$?([\d,]+)",
        r"raise[\s:]+\$?([\d,]+)",
    ],
}

SECTION_HEADERS = [
    "executive summary", "problem", "solution", "market",
    "business model", "team", "financials", "funding",
]


class DocExtractionSkill(BaseSkill):
    """Skill for extracting data from uploaded documents."""

    name = "doc_extraction"
    description = "Extract structured data from documents (PDF, DOCX, Excel, images, text)"

    def _register_tools(self) -> None:
        self._add_tool(Tool(
            name="extract_from_document",
            description="Extract data from a single document file",
            parameters=[
                ToolParameter(name="file_path", type="string", description="Absolute path to the document"),
                ToolParameter(name="filename", type="string", description="Original filename with extension"),
            ],
            handler=self._extract_from_document,
        ))

        self._add_tool(Tool(
            name="extract_from_documents",
            description="Extract and merge data from multiple documents",
            parameters=[
                ToolParameter(name="documents", type="array",
                              description="List of {file_path, filename} objects",
                              items_type="object"),
            ],
            handler=self._extract_from_documents,
        ))

    async def _extract_from_document(self, file_path: str, filename: str) -> SkillResult:
        """Extract data from a single document."""
        if not os.path.exists(file_path):
            return SkillResult.fail(f"File not found: {file_path}")

        file_ext = os.path.splitext(filename)[1].lower()

        try:
            if file_ext == ".pdf":
                raw = await self._extract_pdf(file_path)
            elif file_ext in (".docx", ".doc"):
                raw = await self._extract_docx(file_path)
            elif file_ext in (".xlsx", ".xls"):
                raw = await self._extract_excel(file_path)
            elif file_ext in (".pptx", ".ppt"):
                raw = await self._extract_pptx(file_path)
            elif file_ext in (".png", ".jpg", ".jpeg"):
                raw = await self._extract_image(file_path, filename)
            elif file_ext in (".txt", ".md", ".json", ".csv"):
                raw = await self._extract_text(file_path)
            else:
                return SkillResult.fail(f"Unsupported file type: {file_ext}")

            parsed = self._parse_text_content(raw.get("raw_text", ""))
            raw.update(parsed)

            return SkillResult.ok(
                data=raw,
                message=f"Extracted data from {filename}",
            )
        except Exception as e:
            logger.error(f"Extraction failed for {filename}: {e}")
            return SkillResult.fail(f"Extraction failed: {str(e)}")

    async def _extract_from_documents(self, documents: List[Dict[str, str]]) -> SkillResult:
        """Extract and merge data from multiple documents."""
        merged: Dict[str, Any] = {
            "company_name": None,
            "industry": None,
            "financial_data": {},
            "raw_sections": {},
            "combined_text": "",
        }
        warnings: List[str] = []

        for doc in documents:
            file_path = doc.get("file_path", "")
            filename = doc.get("filename", "")

            result = await self._extract_from_document(file_path, filename)
            if not result.success:
                warnings.append(f"Failed to extract from {filename}: {result.message}")
                continue

            data = result.data
            if not merged["company_name"] and data.get("company_name"):
                merged["company_name"] = data["company_name"]
            if not merged["industry"] and data.get("industry"):
                merged["industry"] = data["industry"]
            if data.get("financial_data"):
                merged["financial_data"].update(data["financial_data"])
            if data.get("sections"):
                merged["raw_sections"].update(data["sections"])
            if data.get("raw_text"):
                merged["combined_text"] += "\n\n" + data["raw_text"]

        if warnings and not merged["combined_text"]:
            return SkillResult.fail("All document extractions failed", errors=warnings)

        return SkillResult.ok(data=merged, message=f"Extracted from {len(documents)} documents") if not warnings else SkillResult.partial(
            data=merged,
            message=f"Extracted from {len(documents) - len(warnings)}/{len(documents)} documents",
            errors=warnings,
        )

    # ---- format-specific extractors ----

    async def _extract_pdf(self, file_path: str) -> Dict[str, Any]:
        try:
            import PyPDF2
            with open(file_path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            return {"raw_text": text}
        except ImportError:
            return {"raw_text": "PDF extraction requires PyPDF2"}

    async def _extract_docx(self, file_path: str) -> Dict[str, Any]:
        try:
            from docx import Document as DocxDocument
            docx = DocxDocument(file_path)
            text = "\n".join(p.text for p in docx.paragraphs)
            return {"raw_text": text}
        except ImportError:
            return {"raw_text": "DOCX extraction requires python-docx"}

    async def _extract_pptx(self, file_path: str) -> Dict[str, Any]:
        """Extract text from PowerPoint slides."""
        try:
            from pptx import Presentation
            prs = Presentation(file_path)
            slides = []
            all_text_parts = []
            for i, slide in enumerate(prs.slides, start=1):
                slide_text = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text:
                        slide_text.append(shape.text)
                # Speaker notes
                notes = ""
                try:
                    if slide.has_notes_slide:
                        notes = slide.notes_slide.notes_text_frame.text or ""
                except Exception:
                    pass
                joined = "\n".join(slide_text)
                slides.append({"slide_num": i, "text": joined, "notes": notes})
                all_text_parts.append(f"--- Slide {i} ---\n{joined}")
                if notes:
                    all_text_parts.append(f"[Notes]: {notes}")
            return {
                "raw_text": "\n\n".join(all_text_parts),
                "slides": slides,
                "slide_count": len(slides),
            }
        except ImportError:
            return {"raw_text": "PPTX extraction requires python-pptx"}

    async def _extract_excel(self, file_path: str) -> Dict[str, Any]:
        try:
            import pandas as pd
            df = pd.read_excel(file_path)
            return {
                "financial_data": {
                    "columns": df.columns.tolist(),
                    "row_count": len(df),
                    "data_preview": df.head().to_dict(),
                },
                "raw_text": df.to_string(),
            }
        except ImportError:
            return {"raw_text": "Excel extraction requires pandas and openpyxl"}

    async def _extract_image(self, file_path: str, filename: str) -> Dict[str, Any]:
        """Extract text from image using AI vision or OCR."""
        if settings.kimi_api_key:
            return await self._extract_image_with_ai(file_path, filename)
        try:
            import pytesseract
            from PIL import Image
            image = Image.open(file_path)
            text = pytesseract.image_to_string(image)
            return {"raw_text": text}
        except ImportError:
            return {"raw_text": "Image extraction requires pytesseract and PIL"}

    async def _extract_image_with_ai(self, file_path: str, filename: str) -> Dict[str, Any]:
        import base64

        with open(file_path, "rb") as f:
            image_data = base64.b64encode(f.read()).decode("utf-8")

        api_base, api_key, model = settings.kimi_api_base, settings.kimi_api_key, settings.kimi_model

        ext = os.path.splitext(filename)[1].lower()
        mime_type = "image/png" if ext == ".png" else "image/jpeg"

        payload = {
            "model": model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "Extract all text and business information from this image."},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_data}"}},
                ],
            }],
            "max_tokens": 2000,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            result = response.json()

        text = result["choices"][0]["message"]["content"]
        return {"raw_text": text}

    async def _extract_text(self, file_path: str) -> Dict[str, Any]:
        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read()
        return {"raw_text": text}

    # ---- parsing helpers ----

    def _parse_text_content(self, text: str) -> Dict[str, Any]:
        """Parse text to extract structured data and section boundaries."""
        result: Dict[str, Any] = {}

        for field_name, patterns in EXTRACTION_PATTERNS.items():
            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    result[field_name] = match.group(1).strip()
                    break

        sections: Dict[str, str] = {}
        text_lower = text.lower()
        for header in SECTION_HEADERS:
            start = text_lower.find(header)
            if start != -1:
                end = len(text)
                for next_header in SECTION_HEADERS:
                    if next_header != header:
                        next_start = text_lower.find(next_header, start + len(header))
                        if next_start != -1 and next_start < end:
                            end = next_start
                sections[header.replace(" ", "_")] = text[start:end].strip()

        result["sections"] = sections
        return result
