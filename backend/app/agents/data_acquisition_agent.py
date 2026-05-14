"""
Data Acquisition Agent - Consolidated document reading and market research.

This agent consolidates DocReaderAgent and ResearcherAgent with two modes:
- doc_mode: Extract data from uploaded documents (internal data)
- research_mode: Conduct market research (external data)

Both modes can run in parallel for faster data gathering.
"""

from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from enum import Enum
import logging
import asyncio
import json
import os
import httpx

from app.agents.base import BaseAgent, AgentState, Document, ExtractedData, ResearchData
from app.core.config import settings

logger = logging.getLogger(__name__)


class AcquisitionMode(str, Enum):
    """Data acquisition modes."""
    DOC_MODE = "doc_mode"
    RESEARCH_MODE = "research_mode"
    PARALLEL = "parallel"  # Run both modes concurrently


@dataclass
class AcquisitionRequest:
    """Request for data acquisition."""
    mode: AcquisitionMode = AcquisitionMode.PARALLEL
    documents: List[Document] = field(default_factory=list)
    research_queries: List[str] = field(default_factory=list)
    industry: str = ""
    company_name: str = ""
    context: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AcquisitionResult:
    """Result from data acquisition."""
    extracted_data: Optional[ExtractedData] = None
    research_data: Optional[ResearchData] = None
    doc_mode_status: str = "not_run"
    research_mode_status: str = "not_run"
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class DataAcquisitionAgent(BaseAgent):
    """
    Consolidated agent for data acquisition.

    Combines document reading and market research capabilities
    with support for parallel execution.
    """

    name = "data_acquisition"
    description = "Extract data from documents and conduct market research"

    # Document extraction patterns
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

    # Research fields
    RESEARCH_FIELDS = [
        "market_size",
        "growth_rate",
        "competitors",
        "industry_trends",
        "pricing_benchmarks"
    ]

    MIN_CONFIDENCE = 0.70

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key

    def validate_input(self, state: AgentState) -> bool:
        """Validate input for data acquisition."""
        # Can run if we have documents OR business context for research
        has_docs = bool(state.get("documents"))
        has_context = bool(state.get("intake_brief") or state.get("industry"))
        return has_docs or has_context

    async def process(self, state: AgentState) -> AgentState:
        """
        Process data acquisition in the specified mode.

        By default, runs both doc_mode and research_mode in parallel.
        """
        mode = state.get("acquisition_mode", AcquisitionMode.PARALLEL)
        documents = state.get("documents", [])

        # Build context
        intake_brief = state.get("intake_brief", {})
        industry = intake_brief.get("industry") or state.get("industry", "general")
        company_name = intake_brief.get("company_name") or state.get("company_name", "the company")

        request = AcquisitionRequest(
            mode=mode,
            documents=documents,
            industry=industry,
            company_name=company_name,
            context=intake_brief
        )

        result = await self._acquire_data(request, state)

        # Update state
        if result.extracted_data:
            state["extracted_data"] = result.extracted_data
        if result.research_data:
            state["research_data"] = result.research_data

        state["acquisition_result"] = {
            "doc_mode_status": result.doc_mode_status,
            "research_mode_status": result.research_mode_status,
            "errors": result.errors,
            "warnings": result.warnings
        }

        state["current_step"] = self.name
        state["step_history"] = state.get("step_history", []) + [self.name]

        # Set error if both modes failed
        if result.doc_mode_status == "failed" and result.research_mode_status == "failed":
            state["error"] = "Both document extraction and research failed"
        elif result.errors:
            state["acquisition_warnings"] = result.errors

        return state

    async def _acquire_data(
        self,
        request: AcquisitionRequest,
        state: AgentState
    ) -> AcquisitionResult:
        """Execute data acquisition based on mode."""
        result = AcquisitionResult()

        if request.mode == AcquisitionMode.PARALLEL:
            # Run both modes in parallel
            tasks = []

            if request.documents:
                tasks.append(self._run_doc_mode(request.documents, result))
            else:
                result.doc_mode_status = "skipped"

            tasks.append(self._run_research_mode(request, state, result))

            await asyncio.gather(*tasks, return_exceptions=True)

        elif request.mode == AcquisitionMode.DOC_MODE:
            if request.documents:
                await self._run_doc_mode(request.documents, result)
            else:
                result.doc_mode_status = "skipped"
                result.warnings.append("No documents provided for doc_mode")

        elif request.mode == AcquisitionMode.RESEARCH_MODE:
            await self._run_research_mode(request, state, result)

        return result

    async def _run_doc_mode(
        self,
        documents: List[Document],
        result: AcquisitionResult
    ) -> None:
        """Run document extraction mode."""
        try:
            extracted_data = ExtractedData()
            raw_sections: Dict[str, str] = {}

            for doc in documents:
                try:
                    doc_result = await self._extract_from_document(doc)
                    self._merge_extracted_data(extracted_data, doc_result, raw_sections)
                    doc.extraction_status = "completed"
                except Exception as e:
                    logger.error(f"Error extracting from {doc.filename}: {e}")
                    doc.extraction_status = "failed"
                    result.warnings.append(f"Failed to extract from {doc.filename}: {str(e)}")

            extracted_data.raw_sections = raw_sections
            result.extracted_data = extracted_data
            result.doc_mode_status = "completed"

        except Exception as e:
            logger.error(f"Doc mode failed: {e}")
            result.doc_mode_status = "failed"
            result.errors.append(f"Document extraction failed: {str(e)}")

    async def _run_research_mode(
        self,
        request: AcquisitionRequest,
        state: AgentState,
        result: AcquisitionResult
    ) -> None:
        """Run market research mode."""
        try:
            # Identify gaps based on extracted data
            gaps = self._identify_research_gaps(result.extracted_data, request.research_queries)

            if not gaps:
                result.research_mode_status = "skipped"
                result.research_data = ResearchData()
                return

            # Conduct research
            research_data = await self._conduct_research(
                industry=request.industry,
                company_name=request.company_name,
                gaps=gaps,
                context=request.context
            )

            # Calculate confidence
            avg_confidence = self._calculate_confidence(research_data)

            if avg_confidence < self.MIN_CONFIDENCE:
                result.warnings.append(
                    f"Research data has low confidence ({avg_confidence:.0%})"
                )

            result.research_data = research_data
            result.research_mode_status = "completed"

        except Exception as e:
            logger.error(f"Research mode failed: {e}")
            result.research_mode_status = "failed"
            result.errors.append(f"Market research failed: {str(e)}")

    async def _extract_from_document(self, doc: Document) -> Dict[str, Any]:
        """Extract data from a single document."""
        file_ext = os.path.splitext(doc.filename)[1].lower()

        if file_ext == ".pdf":
            return await self._extract_pdf(doc)
        elif file_ext in [".docx", ".doc"]:
            return await self._extract_docx(doc)
        elif file_ext in [".xlsx", ".xls"]:
            return await self._extract_excel(doc)
        elif file_ext in [".png", ".jpg", ".jpeg"]:
            return await self._extract_image(doc)
        elif file_ext == ".txt":
            return await self._extract_text(doc)
        else:
            raise ValueError(f"Unsupported file type: {file_ext}")

    async def _extract_pdf(self, doc: Document) -> Dict[str, Any]:
        """Extract data from PDF document."""
        try:
            import PyPDF2

            with open(doc.file_path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                text = ""
                for page in reader.pages:
                    text += page.extract_text() + "\n"

            doc.extracted_text = text
            return self._parse_text_content(text)

        except ImportError:
            logger.warning("PyPDF2 not installed")
            return {"raw_text": "PDF extraction requires PyPDF2"}
        except Exception as e:
            logger.error(f"PDF extraction error: {e}")
            raise

    async def _extract_docx(self, doc: Document) -> Dict[str, Any]:
        """Extract data from Word document."""
        try:
            from docx import Document as DocxDocument

            docx = DocxDocument(doc.file_path)
            text = "\n".join([p.text for p in docx.paragraphs])

            doc.extracted_text = text
            return self._parse_text_content(text)

        except ImportError:
            logger.warning("python-docx not installed")
            return {"raw_text": "DOCX extraction requires python-docx"}
        except Exception as e:
            logger.error(f"DOCX extraction error: {e}")
            raise

    async def _extract_excel(self, doc: Document) -> Dict[str, Any]:
        """Extract data from Excel spreadsheet."""
        try:
            import pandas as pd

            df = pd.read_excel(doc.file_path)

            return {
                "financial_data": {
                    "columns": df.columns.tolist(),
                    "row_count": len(df),
                    "data_preview": df.head().to_dict()
                },
                "raw_text": df.to_string()
            }

        except ImportError:
            logger.warning("pandas/openpyxl not installed")
            return {"raw_text": "Excel extraction requires pandas and openpyxl"}
        except Exception as e:
            logger.error(f"Excel extraction error: {e}")
            raise

    async def _extract_image(self, doc: Document) -> Dict[str, Any]:
        """Extract text from image using AI vision or OCR."""
        if self.kimi_api_key:
            return await self._extract_image_with_ai(doc)

        try:
            import pytesseract
            from PIL import Image

            image = Image.open(doc.file_path)
            text = pytesseract.image_to_string(image)

            doc.extracted_text = text
            return self._parse_text_content(text)

        except ImportError:
            return {"raw_text": "Image extraction requires pytesseract and PIL"}
        except Exception as e:
            logger.error(f"Image extraction error: {e}")
            raise

    async def _extract_image_with_ai(self, doc: Document) -> Dict[str, Any]:
        """Extract text from image using AI vision API."""
        import base64

        with open(doc.file_path, 'rb') as f:
            image_data = base64.b64encode(f.read()).decode('utf-8')

        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        ext = os.path.splitext(doc.filename)[1].lower()
        mime_type = "image/png" if ext == ".png" else "image/jpeg"

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Extract all text and business information from this image."
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{image_data}"}
                        }
                    ]
                }
            ],
            "max_tokens": 4000,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload
            )
            response.raise_for_status()
            result = response.json()

        text = result["choices"][0]["message"]["content"]
        doc.extracted_text = text
        return self._parse_text_content(text)

    async def _extract_text(self, doc: Document) -> Dict[str, Any]:
        """Extract data from plain text file."""
        with open(doc.file_path, 'r', encoding='utf-8') as f:
            text = f.read()

        doc.extracted_text = text
        return self._parse_text_content(text)

    def _parse_text_content(self, text: str) -> Dict[str, Any]:
        """Parse text content to extract structured data."""
        import re

        result = {"raw_text": text}

        # Extract using patterns
        for field, patterns in self.EXTRACTION_PATTERNS.items():
            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    result[field] = match.group(1).strip()
                    break

        # Extract sections based on common headers
        sections = {}
        section_headers = [
            "executive summary", "problem", "solution", "market",
            "business model", "team", "financials", "funding"
        ]

        text_lower = text.lower()
        for header in section_headers:
            start = text_lower.find(header)
            if start != -1:
                end = len(text)
                for next_header in section_headers:
                    if next_header != header:
                        next_start = text_lower.find(next_header, start + len(header))
                        if next_start != -1 and next_start < end:
                            end = next_start
                sections[header.replace(" ", "_")] = text[start:end].strip()

        result["sections"] = sections
        return result

    def _merge_extracted_data(
        self,
        target: ExtractedData,
        source: Dict[str, Any],
        raw_sections: Dict[str, str]
    ) -> None:
        """Merge extracted data from a document into the target."""
        if not target.company_name and source.get("company_name"):
            target.company_name = source["company_name"]

        if not target.industry and source.get("industry"):
            target.industry = source["industry"]

        if source.get("financial_data"):
            if target.financial_data is None:
                target.financial_data = {}
            target.financial_data.update(source["financial_data"])

        if source.get("sections"):
            raw_sections.update(source["sections"])

        if source.get("raw_text"):
            if "combined_text" not in raw_sections:
                raw_sections["combined_text"] = ""
            raw_sections["combined_text"] += "\n\n" + source["raw_text"]

    def _identify_research_gaps(
        self,
        extracted_data: Optional[ExtractedData],
        explicit_queries: List[str]
    ) -> List[str]:
        """Identify what research is needed."""
        gaps = list(explicit_queries) if explicit_queries else []

        if not extracted_data:
            return self.RESEARCH_FIELDS.copy()

        # Check market data
        if not extracted_data.market_data:
            gaps.extend(["market_size", "growth_rate", "industry_trends"])
        else:
            if "market_size" not in extracted_data.market_data:
                gaps.append("market_size")
            if "growth_rate" not in extracted_data.market_data:
                gaps.append("growth_rate")

        # Always research competitors
        if "competitors" not in gaps:
            gaps.append("competitors")

        # Check pricing
        if not extracted_data.financial_data or "pricing" not in extracted_data.financial_data:
            if "pricing_benchmarks" not in gaps:
                gaps.append("pricing_benchmarks")

        return list(set(gaps))

    async def _conduct_research(
        self,
        industry: str,
        company_name: str,
        gaps: List[str],
        context: Dict[str, Any]
    ) -> ResearchData:
        """Conduct AI-powered market research."""
        research_data = ResearchData()

        prompt = self._build_research_prompt(industry, company_name, gaps, context)

        if self.kimi_api_key:
            result = await self._call_ai_for_research(
                prompt, settings.kimi_api_base, self.kimi_api_key, settings.kimi_model
            )
        else:
            result = self._get_placeholder_research(industry)

        self._populate_research_data(research_data, result)
        return research_data

    def _build_research_prompt(
        self,
        industry: str,
        company_name: str,
        gaps: List[str],
        context: Dict[str, Any]
    ) -> str:
        """Build research prompt for AI."""
        context_info = ""
        if context:
            context_info = f"""
Company: {context.get('company_name', company_name)}
Industry: {context.get('industry', industry)}
Description: {context.get('business_description', 'Not provided')}
"""

        return f"""You are a market research analyst. Research the following:

{context_info}

Research these data points: {', '.join(gaps)}

Return JSON with this structure:
{{
    "market_size": {{"value": "string", "confidence": 0.0-1.0, "source": "string"}},
    "growth_rate": {{"value": "string", "confidence": 0.0-1.0, "source": "string"}},
    "competitors": [{{"name": "string", "description": "string", "confidence": 0.0-1.0}}],
    "industry_trends": [{{"trend": "string", "impact": "string", "confidence": 0.0-1.0}}],
    "pricing_benchmarks": {{"typical_range": "string", "factors": [], "confidence": 0.0-1.0}}
}}

Be realistic with confidence levels (0.5-0.7 for estimates, 0.7-0.85 for known data)."""

    async def _call_ai_for_research(
        self,
        prompt: str,
        api_base: str,
        api_key: str,
        model: str
    ) -> Dict[str, Any]:
        """Call AI API for research."""
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You are a market research analyst. Respond only with valid JSON."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": settings.kimi_chat_temperature,
                    "top_p": 0.95,
                    "max_tokens": 4000,
                    "thinking": {"type": "disabled"},
                }
            )
            response.raise_for_status()
            result = response.json()

        content = result["choices"][0]["message"]["content"]

        try:
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]
            return json.loads(content)
        except json.JSONDecodeError:
            logger.warning("Failed to parse research response as JSON")
            return {"raw_response": content}

    def _get_placeholder_research(self, industry: str) -> Dict[str, Any]:
        """Get placeholder research data when AI is unavailable."""
        return {
            "market_size": {
                "value": f"The {industry} market is estimated at several billion USD",
                "confidence": 0.4,
                "source": "General estimate"
            },
            "growth_rate": {
                "value": "5-10% annual growth expected",
                "confidence": 0.4,
                "source": "Industry average"
            },
            "competitors": [{
                "name": "Major Competitor",
                "description": "Market leader",
                "confidence": 0.3
            }],
            "industry_trends": [{
                "trend": "Digital transformation",
                "impact": "Increasing demand for tech solutions",
                "confidence": 0.5
            }],
            "pricing_benchmarks": {
                "typical_range": "Varies by segment",
                "factors": ["Quality", "Brand", "Features"],
                "confidence": 0.3
            }
        }

    def _populate_research_data(self, research_data: ResearchData, result: Dict[str, Any]) -> None:
        """Populate ResearchData from research results."""
        if "market_size" in result:
            ms = result["market_size"]
            research_data.market_size = ms.get("value", "")
            research_data.sources.append({
                "field": "market_size",
                "description": ms.get("source", "AI research"),
                "type": "market_research",
                "confidence": ms.get("confidence", 0.5)
            })

        if "growth_rate" in result:
            gr = result["growth_rate"]
            research_data.growth_rate = gr.get("value", "")
            research_data.sources.append({
                "field": "growth_rate",
                "description": gr.get("source", "AI research"),
                "type": "market_research",
                "confidence": gr.get("confidence", 0.5)
            })

        if "competitors" in result:
            research_data.competitors = result["competitors"]

        if "industry_trends" in result:
            research_data.industry_trends = [
                t.get("trend", "") for t in result["industry_trends"]
            ]

        if "pricing_benchmarks" in result:
            research_data.pricing_benchmarks = result["pricing_benchmarks"]

    def _calculate_confidence(self, research_data: ResearchData) -> float:
        """Calculate average confidence score."""
        if not research_data.sources:
            return 0.0
        confidences = [s.get("confidence", 0.5) for s in research_data.sources]
        return sum(confidences) / len(confidences)

    # Dynamic data request methods (for bidirectional communication)
    async def request_additional_research(
        self,
        state: AgentState,
        queries: List[str]
    ) -> AgentState:
        """Request additional research based on identified gaps."""
        logger.info(f"Additional research requested: {queries}")

        request = AcquisitionRequest(
            mode=AcquisitionMode.RESEARCH_MODE,
            research_queries=queries,
            industry=state.get("industry", "general"),
            company_name=state.get("company_name", "the company"),
            context=state.get("intake_brief", {})
        )

        result = await self._acquire_data(request, state)

        # Merge with existing research data
        if result.research_data and state.get("research_data"):
            existing = state["research_data"]
            new_data = result.research_data

            if new_data.market_size and not existing.market_size:
                existing.market_size = new_data.market_size
            if new_data.growth_rate and not existing.growth_rate:
                existing.growth_rate = new_data.growth_rate
            if new_data.competitors:
                existing.competitors.extend(new_data.competitors)
            if new_data.industry_trends:
                existing.industry_trends.extend(new_data.industry_trends)
            existing.sources.extend(new_data.sources)
        elif result.research_data:
            state["research_data"] = result.research_data

        return state

    async def request_doc_section(
        self,
        state: AgentState,
        sections: List[str]
    ) -> AgentState:
        """Request specific sections to be re-extracted from documents."""
        logger.info(f"Document section re-extraction requested: {sections}")

        documents = state.get("documents", [])
        if not documents:
            logger.warning("No documents available for re-extraction")
            return state

        # Re-run doc mode with focus on specific sections
        result = AcquisitionResult()
        await self._run_doc_mode(documents, result)

        if result.extracted_data:
            # Merge specific sections
            if state.get("extracted_data"):
                for section in sections:
                    if section in result.extracted_data.raw_sections:
                        state["extracted_data"].raw_sections[section] = \
                            result.extracted_data.raw_sections[section]
            else:
                state["extracted_data"] = result.extracted_data

        return state
