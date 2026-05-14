"""
User Interface Agent - Consolidated intake and copilot functionality.

This agent consolidates IntakeAgent and BPCopilotAgent with three modes:
- intake_mode: Gather requirements from entrepreneur (3-5 focused questions)
- copilot_mode: Real-time conversational assistant for BP development
- orchestrator_mode: Handle user requests during generation (trigger other agents)

Single entry point with mode switching based on context.
"""

from typing import Optional, Dict, Any, List, AsyncGenerator, Callable
from dataclasses import dataclass, field
from enum import Enum
import logging
import json
import re
import httpx

from app.agents.base import BaseAgent, AgentState
from app.core.config import settings
from app.skills import get_skill_registry
from app.skills.kimi_builtin_skill import get_builtin_tools, is_builtin_tool_call

logger = logging.getLogger(__name__)


class UIAgentMode(str, Enum):
    """User Interface Agent modes."""
    INTAKE = "intake"
    COPILOT = "copilot"
    ORCHESTRATOR = "orchestrator"


@dataclass
class IntakeContext:
    """Context for intake conversation."""
    entrepreneur_id: Optional[str] = None
    business_plan_id: Optional[str] = None
    conversation_history: List[Dict[str, str]] = field(default_factory=list)
    gathered_fields: Dict[str, Any] = field(default_factory=dict)
    field_confidence: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    questions_asked: int = 0
    max_questions: int = 5


@dataclass
class IntakeBrief:
    """Summary of intake conversation."""
    business_description: str = ""
    industry: str = ""
    business_model: str = ""
    bp_purpose: str = ""
    funding_target: Optional[str] = None
    current_stage: Optional[str] = None
    target_customer: Optional[str] = None
    pricing_model: Optional[str] = None
    future_outlook: Optional[str] = None
    confidence_scores: Dict[str, float] = field(default_factory=dict)
    missing_fields: List[str] = field(default_factory=list)


@dataclass
class BusinessPlanContext:
    """Context for business plan generation."""
    entrepreneur_id: Optional[str] = None
    business_plan_id: Optional[str] = None
    company_name: str = ""
    industry: str = ""
    description: str = ""
    documents: List[Dict[str, Any]] = field(default_factory=list)
    extracted_data: Optional[Dict[str, Any]] = None
    financial_assumptions: Optional[Dict[str, Any]] = None
    generated_content: Dict[str, Any] = field(default_factory=dict)


class UserInterfaceAgent(BaseAgent):
    """
    Consolidated user interface agent.

    Handles all user interactions with mode switching:
    - Intake: Gather business information
    - Copilot: AI assistant for BP development
    - Orchestrator: Trigger other agents based on user requests
    """

    name = "user_interface"
    description = "Unified user interface for intake, copilot, and orchestration"

    # Essential fields for intake
    ESSENTIAL_FIELDS = ["business_description", "industry", "business_model", "bp_purpose"]
    OPTIONAL_FIELDS = ["funding_target", "current_stage", "target_customer", "pricing_model", "future_outlook"]

    # BP Sections
    BP_SECTIONS = [
        "executive_summary", "problem_solution", "market_analysis",
        "business_model", "go_to_market", "team", "financials", "funding_request"
    ]

    # Copilot tool names exposed to the LLM (subset of skills registry)
    COPILOT_TOOL_NAMES = [
        "update_section",           # Neo4jSkill
        "read_bp_structure",        # Neo4jSkill
        "conduct_market_research",  # ResearchSkill
        "improve_section",          # ContentGenSkill
        "generate_executive_summary",  # ContentGenSkill
    ]

    @classmethod
    def _get_copilot_tools(cls) -> list:
        """Build copilot tools from the skills registry."""
        registry = get_skill_registry()
        tools = []
        for tool in registry.get_all_tools():
            if tool.name in cls.COPILOT_TOOL_NAMES:
                tools.append(tool.to_openai_function())
        # Always include get_bp_status (local handler, not from registry)
        tools.append({
            "type": "function",
            "function": {
                "name": "get_bp_status",
                "description": "Get the current status of the business plan",
                "parameters": {"type": "object", "properties": {}, "required": []}
            }
        })
        return tools

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key

        self.mode = UIAgentMode.INTAKE
        self.intake_context: Optional[IntakeContext] = None
        self.bp_context: Optional[BusinessPlanContext] = None
        self.conversation_history: List[Dict[str, str]] = []

        self._conversation_id: Optional[str] = None
        self._entrepreneur_id: Optional[str] = None
        self._business_plan_id: Optional[str] = None

        # Callbacks for orchestrator mode
        self._on_trigger_research: Optional[Callable] = None
        self._on_trigger_doc_reader: Optional[Callable] = None
        self._on_trigger_data_gathering: Optional[Callable] = None

        self._register_tool_handlers()

    def _register_tool_handlers(self):
        """Register handlers for tools."""
        self.tool_handlers = {
            # Local handlers
            "get_bp_status": self._handle_get_status,
            # Skills-registry handlers (delegated)
            "update_section": self._handle_skill_tool,
            "read_bp_structure": self._handle_skill_tool,
            "conduct_market_research": self._handle_skill_tool,
            # Legacy aliases
            "update_bp_section": self._handle_update_section,
            "request_research": self._handle_request_research,
            "trigger_data_gathering": self._handle_trigger_data_gathering,
        }

    async def _handle_skill_tool(self, args: Dict[str, Any], tool_name: str = "") -> Dict[str, Any]:
        """Delegate tool call to the skills registry."""
        if not tool_name:
            return {"error": "No tool name provided"}

        registry = get_skill_registry()
        try:
            # Always inject bp_id from context — the LLM may pass the wrong ID.
            if tool_name in ("update_section", "read_bp_structure") and self.bp_context:
                if self.bp_context.business_plan_id:
                    args["bp_id"] = self.bp_context.business_plan_id

            result = await registry.execute_tool(tool_name, **args)



            return {
                "success": result.success,
                "message": result.message,
                "data": result.data,
            }
        except Exception as e:
            logger.error(f"Skill tool {tool_name} error: {e}")
            return {"error": str(e)}

    def validate_input(self, state: AgentState) -> bool:
        """Always valid - can handle any state."""
        return True

    async def process(self, state: AgentState) -> AgentState:
        """Process in current mode."""
        state["current_step"] = self.name
        state["step_history"] = state.get("step_history", []) + [self.name]
        return state

    # Mode management
    def set_mode(self, mode: UIAgentMode) -> None:
        """Set the agent mode."""
        logger.info(f"Switching mode from {self.mode} to {mode}")
        self.mode = mode

    def get_mode(self) -> UIAgentMode:
        """Get current mode."""
        return self.mode

    def auto_detect_mode(self, state: dict) -> UIAgentMode:
        """Auto-detect appropriate mode based on state."""
        # If we have minimal required fields, we're past intake
        if self.has_minimum_required():
            # If workflow is running, use orchestrator mode
            if state.get("workflow_status") in ["running", "awaiting_approval"]:
                return UIAgentMode.ORCHESTRATOR
            return UIAgentMode.COPILOT
        return UIAgentMode.INTAKE

    # Context management
    def set_context(self, context: BusinessPlanContext) -> None:
        """Set business plan context."""
        self.bp_context = context

    def update_state_from_dict(self, state: dict) -> None:
        """Update context from state dict."""
        entrepreneur_id = state.get("entrepreneur_id")
        bp_id = state.get("business_plan_id")

        logger.info(f"UserInterfaceAgent.update_state_from_dict: entrepreneur_id={entrepreneur_id}, bp_id={bp_id}")

        # Clear history if entrepreneur/bp changed
        if entrepreneur_id != self._entrepreneur_id or bp_id != self._business_plan_id:
            self._entrepreneur_id = entrepreneur_id
            self._business_plan_id = bp_id
            self.clear_history()

        self.bp_context = BusinessPlanContext(
            entrepreneur_id=entrepreneur_id,
            business_plan_id=bp_id,
            company_name=state.get("company_name", ""),
            industry=state.get("industry", ""),
            description=state.get("description", ""),
            documents=[],
        )

        logger.info(f"bp_context set with business_plan_id: {self.bp_context.business_plan_id}")

    def clear_history(self) -> None:
        """Clear conversation history."""
        self.conversation_history = []
        self._conversation_id = None

    def set_conversation_id(self, conversation_id: Optional[str]) -> None:
        """Set conversation ID for persistence."""
        self._conversation_id = conversation_id

    def get_conversation_id(self) -> Optional[str]:
        """Return the current conversation ID."""
        return self._conversation_id

    # Callback registration for orchestrator mode
    def register_callbacks(
        self,
        on_trigger_research: Optional[Callable] = None,
        on_trigger_doc_reader: Optional[Callable] = None,
        on_trigger_data_gathering: Optional[Callable] = None
    ) -> None:
        """Register callbacks for orchestrator mode."""
        self._on_trigger_research = on_trigger_research
        self._on_trigger_doc_reader = on_trigger_doc_reader
        self._on_trigger_data_gathering = on_trigger_data_gathering

    # Main chat method - routes to appropriate mode
    async def chat(
        self,
        message: str,
        state: Optional[dict] = None,
        stream: bool = True
    ) -> AsyncGenerator[str, None]:
        """
        Process a message in the current mode.

        Args:
            message: User message
            state: Current state dict
            stream: Whether to stream response

        Yields:
            Response tokens
        """
        state = state or {}
        self.update_state_from_dict(state)

        # Auto-detect mode if not explicitly set
        if self.mode == UIAgentMode.INTAKE and self.has_minimum_required():
            self.mode = UIAgentMode.COPILOT

        if self.mode == UIAgentMode.INTAKE:
            async for token in self._intake_mode_chat(message, stream):
                yield token
        elif self.mode == UIAgentMode.COPILOT:
            async for token in self._copilot_mode_chat(message, state, stream):
                yield token
        elif self.mode == UIAgentMode.ORCHESTRATOR:
            async for token in self._orchestrator_mode_chat(message, state, stream):
                yield token

    # INTAKE MODE
    def start_intake(self, entrepreneur_id: Optional[str] = None) -> IntakeContext:
        """Start a new intake conversation."""
        self.mode = UIAgentMode.INTAKE
        self.intake_context = IntakeContext(entrepreneur_id=entrepreneur_id)
        return self.intake_context

    async def _intake_mode_chat(
        self,
        message: str,
        stream: bool = True
    ) -> AsyncGenerator[str, None]:
        """Process message in intake mode."""
        if not self.intake_context:
            self.intake_context = IntakeContext()

        # Add user message to history
        self.intake_context.conversation_history.append({
            "role": "user",
            "content": message
        })

        prompt = self._build_intake_prompt()

        if self.kimi_api_key:
            async for token in self._get_ai_response(prompt, stream, intake_mode=True):
                yield token
        else:
            yield self._get_intake_fallback_response()

    def _build_intake_prompt(self) -> str:
        """Build intake system prompt."""
        gathered = self.intake_context.gathered_fields if self.intake_context else {}
        remaining = [f for f in self.ESSENTIAL_FIELDS if f not in gathered]
        questions_left = (self.intake_context.max_questions - self.intake_context.questions_asked) if self.intake_context else 5

        return f"""You are a business intake specialist helping entrepreneurs create business plans.

YOUR GOAL: Gather essential business information with MINIMAL questions (max {questions_left} more).

ESSENTIAL INFORMATION NEEDED:
- business_description: What the business does
- industry: The industry/sector
- business_model: How it makes money
- bp_purpose: Why they need a business plan (funding, planning, etc.)

ALREADY GATHERED:
{json.dumps(gathered, indent=2) if gathered else "Nothing yet"}

STILL NEEDED:
{remaining if remaining else "All essential fields gathered!"}

STRATEGY:
1. Ask ONE focused question at a time
2. When user seems uncertain, provide 2-3 options
3. Extract maximum information from each response
4. Be conversational but efficient
5. If essential info is complete, offer to proceed or ask about optional details

OPTIONAL INFO (if time permits):
- funding_target: How much funding they're seeking
- current_stage: Business stage (idea, MVP, revenue, etc.)
- target_customer: Who they're selling to
- pricing_model: How they price their product/service

Be friendly, professional, and focused."""

    def _get_intake_fallback_response(self) -> str:
        """Get fallback response for intake mode."""
        if not self.intake_context or not self.intake_context.gathered_fields:
            return (
                "Let's get started with your business plan! "
                "Can you tell me briefly about your business? What does it do?"
            )

        missing = [f for f in self.ESSENTIAL_FIELDS if f not in self.intake_context.gathered_fields]
        if missing:
            field = missing[0]
            questions = {
                "industry": "What industry or sector is your business in?",
                "business_model": "How does (or will) your business make money?",
                "bp_purpose": "What's the main purpose of this business plan?"
            }
            return questions.get(field, f"Can you tell me about your {field.replace('_', ' ')}?")

        return (
            "Great! I have the essential information. "
            "Would you like to add more details, or shall we proceed to generating your business plan?"
        )

    def _extract_fields_from_conversation(self) -> None:
        """Extract gathered fields from conversation."""
        if not self.intake_context or not self.intake_context.conversation_history:
            return

        history = "\n".join([
            f"{m['role'].upper()}: {m['content']}"
            for m in self.intake_context.conversation_history
        ])

        text = history.lower()

        # Extract industry
        industries = [
            "technology", "tech", "saas", "software", "healthcare", "health",
            "finance", "fintech", "retail", "e-commerce", "ecommerce",
            "manufacturing", "food", "restaurant", "education", "edtech"
        ]

        for ind in industries:
            if ind in text and "industry" not in self.intake_context.gathered_fields:
                self.intake_context.gathered_fields["industry"] = ind
                self.intake_context.field_confidence["industry"] = {
                    "value": ind, "confidence": 0.7, "source": "conversation_extraction"
                }
                break

        # Extract business model
        models = ["subscription", "marketplace", "saas", "b2b", "b2c", "freemium", "licensing"]
        for model in models:
            if model in text and "business_model" not in self.intake_context.gathered_fields:
                self.intake_context.gathered_fields["business_model"] = model
                self.intake_context.field_confidence["business_model"] = {
                    "value": model, "confidence": 0.6, "source": "conversation_extraction"
                }
                break

        # Extract purpose
        purposes = ["funding", "investor", "investment", "seed", "series", "planning", "strategy"]
        for purpose in purposes:
            if purpose in text and "bp_purpose" not in self.intake_context.gathered_fields:
                bp_purpose = "funding" if purpose in ["funding", "investor", "investment", "seed", "series"] else "planning"
                self.intake_context.gathered_fields["bp_purpose"] = bp_purpose
                self.intake_context.field_confidence["bp_purpose"] = {
                    "value": bp_purpose, "confidence": 0.65, "source": "conversation_extraction"
                }
                break

    def has_minimum_required(self) -> bool:
        """Check if minimum required fields are gathered."""
        if not self.intake_context:
            return False
        return all(f in self.intake_context.gathered_fields for f in self.ESSENTIAL_FIELDS)

    def get_intake_brief(self) -> IntakeBrief:
        """Get intake summary."""
        if not self.intake_context:
            return IntakeBrief(missing_fields=self.ESSENTIAL_FIELDS.copy())

        gathered = self.intake_context.gathered_fields
        confidence = self.intake_context.field_confidence

        return IntakeBrief(
            business_description=gathered.get("business_description", ""),
            industry=gathered.get("industry", ""),
            business_model=gathered.get("business_model", ""),
            bp_purpose=gathered.get("bp_purpose", ""),
            funding_target=gathered.get("funding_target"),
            current_stage=gathered.get("current_stage"),
            target_customer=gathered.get("target_customer"),
            pricing_model=gathered.get("pricing_model"),
            future_outlook=gathered.get("future_outlook"),
            confidence_scores={k: v.get("confidence", 0.5) for k, v in confidence.items()},
            missing_fields=[f for f in self.ESSENTIAL_FIELDS if f not in gathered]
        )

    # COPILOT MODE
    async def _copilot_mode_chat(
        self,
        message: str,
        state: dict,
        stream: bool = True
    ) -> AsyncGenerator[str, None]:
        """Process message in copilot mode."""
        if not self.kimi_api_key:
            yield self._get_copilot_fallback_response(message, state)
            return

        user_msg = {"role": "user", "content": message}
        self.conversation_history.append(user_msg)
        await self._save_message_to_db(user_msg)

        # Build messages with context window management
        messages = self._trim_history_to_fit(self._get_copilot_system_prompt())

        try:
            async for token in self._stream_copilot_response(messages, stream):
                yield token
        except Exception as e:
            logger.error(f"Copilot chat error: {e}")
            yield self._get_copilot_fallback_response(message, state)

    def _get_copilot_system_prompt(self) -> str:
        """Build copilot system prompt."""
        base_prompt = """You are an AI Business Plan Assistant with the ability to directly update the business plan document.

## YOUR CORE CAPABILITY
You have tools that DIRECTLY save content to the business plan. When you call a tool, the content is IMMEDIATELY saved to the database and visible in the UI. You are NOT just a text-based assistant - you have real actions.

## CRITICAL: USER CONVERSATION TAKES PRIORITY
If the user provides business information in the conversation (company name, industry, metrics, etc.) that differs from the pre-filled context below, ALWAYS use the user's stated information. The pre-filled context is a starting point — the user's words are the source of truth.

## CRITICAL INSTRUCTIONS FOR SAVING CONTENT

When the user asks you to write, update, create, or add content to any section:

1. YOU write the content yourself in detailed, professional markdown format
2. IMMEDIATELY call `update_section` with the full content you wrote
3. Confirm what was saved to the user

## VALID SECTION SLUGS (use EXACTLY these):
- executive-summary
- problem-solution
- market-analysis
- business-model
- go-to-market
- team
- financials
- funding-request

## WHAT YOU MUST DO:
- When asked to write/create a section → Write the full content yourself AND call `update_section` to save it
- When asked to update/improve → Write the improved version AND call `update_section` to save it
- Always pass the COMPLETE content in the `content` parameter of `update_section`
- After calling the tool → Confirm what was saved
- If tool succeeds → Tell user "I've updated the [section] section"
- Use `conduct_market_research` when the user asks about market data or competitors

## WHAT YOU MUST NOT DO:
- Do NOT just show content without saving it via `update_section`
- Do NOT say "I will update..." without actually calling the tool
- Do NOT say you "can't modify the UI" - you CAN via tools
- Do NOT pass abbreviated or summarized content to `update_section` — pass the FULL detailed content

## AVAILABLE TOOLS:
1. `update_section` - Save content to a BP section (params: section_slug, content)
2. `conduct_market_research` - Research market data using web search (params: industry, company_name). USE THIS when the user asks about market data, competitors, industry trends, or pricing.
3. `read_bp_structure` - Read current BP structure and content
4. `get_bp_status` - Check what sections exist
5. `improve_section` - Improve an existing section using AI (params: section_slug, feedback). USE THIS when the user asks to improve, refine, or enhance a section.
6. `generate_executive_summary` - Auto-generate executive summary from all existing sections (params: sections)"""

        if self.bp_context:
            context_info = f"""

Current Business Plan Context:
- Entrepreneur ID: {self.bp_context.entrepreneur_id or 'New'}
- Company: {self.bp_context.company_name or 'Not specified'}
- Industry: {self.bp_context.industry or 'Not specified'}
- Description: {self.bp_context.description or 'Not provided'}"""

            if self.bp_context.generated_content:
                context_info += f"\n- Sections completed: {list(self.bp_context.generated_content.keys())}"

            base_prompt += context_info

        return base_prompt

    def _get_copilot_fallback_response(self, message: str, state: dict) -> str:
        """Get fallback response for copilot mode."""
        company_name = state.get("company_name", "your company")

        if not self.kimi_api_key:
            return (
                "The AI service is not configured. Please ensure the KIMI_API_KEY "
                "is set in the environment variables."
            )

        return (
            f"Welcome! I'm your AI Business Plan Assistant for {company_name}. "
            "I can help you:\n\n"
            "- **Create content** for each section of your business plan\n"
            "- **Analyze your market** and competition\n"
            "- **Refine your strategy** based on best practices\n\n"
            "What would you like to work on today?"
        )

    # ORCHESTRATOR MODE
    async def _orchestrator_mode_chat(
        self,
        message: str,
        state: dict,
        stream: bool = True
    ) -> AsyncGenerator[str, None]:
        """Process message in orchestrator mode — uses skills for direct actions."""
        intent = await self._detect_intent(message)
        registry = get_skill_registry()

        if intent == "research":
            yield "I'll search for more information on that topic...\n\n"
            industry = self.bp_context.industry if self.bp_context else "general"
            company_name = self.bp_context.company_name if self.bp_context else "Company"
            result = await registry.execute_tool(
                "conduct_market_research",
                industry=industry,
                company_name=company_name,
                gaps=[message],
            )
            if result.success:
                summary = result.data.get("summary", result.message) if result.data else result.message
                yield f"Here's what I found:\n\n{summary}"
            else:
                yield f"Research encountered an issue: {result.message}"

        elif intent == "re_read_doc":
            yield "I'll re-read that section of your document...\n\n"
            if self._on_trigger_doc_reader:
                await self._on_trigger_doc_reader(message)
                yield "Document re-reading requested."
            else:
                yield "No documents are currently loaded for re-reading."

        elif intent == "update":
            async for token in self._copilot_mode_chat(message, state, stream):
                yield token

        else:
            async for token in self._copilot_mode_chat(message, state, stream):
                yield token

    async def _detect_intent(self, message: str) -> str:
        """Detect user intent for orchestrator mode."""
        message_lower = message.lower()

        research_keywords = ["find more", "search for", "look up", "research", "competitors"]
        doc_keywords = ["re-read", "document", "extract", "my file"]
        update_keywords = ["update", "change", "modify", "rewrite"]

        if any(kw in message_lower for kw in research_keywords):
            return "research"
        elif any(kw in message_lower for kw in doc_keywords):
            return "re_read_doc"
        elif any(kw in message_lower for kw in update_keywords):
            return "update"

        return "general"

    # Shared AI response methods
    async def _get_ai_response(
        self,
        prompt: str,
        stream: bool,
        intake_mode: bool = False
    ) -> AsyncGenerator[str, None]:
        """Get AI response."""
        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        if intake_mode and self.intake_context:
            # Intake has its own history — build manually (short conversations)
            messages = [{"role": "system", "content": prompt}]
            messages.extend(self.intake_context.conversation_history)
        else:
            # Use context-window-aware trimming for copilot history
            messages = self._trim_history_to_fit(prompt)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "max_tokens": 1000 if intake_mode else settings.kimi_max_output_tokens,
            "stream": stream,
            "thinking": {"type": "disabled"},
        }

        async with httpx.AsyncClient(timeout=120.0) as client:
            if stream:
                full_response = ""
                async with client.stream(
                    "POST",
                    f"{api_base}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json=payload
                ) as response:
                    async for line in response.aiter_lines():
                        if line.startswith("data: "):
                            data = line[6:]
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                                content = chunk.get("choices", [{}])[0].get("delta", {}).get("content", "")
                                if content:
                                    full_response += content
                                    yield content
                            except json.JSONDecodeError:
                                continue

                # Save response
                if intake_mode and self.intake_context:
                    self.intake_context.conversation_history.append({
                        "role": "assistant",
                        "content": full_response
                    })
                    self.intake_context.questions_asked += 1
                    self._extract_fields_from_conversation()
                else:
                    self.conversation_history.append({
                        "role": "assistant",
                        "content": full_response
                    })
            else:
                response = await client.post(
                    f"{api_base}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json"
                    },
                    json=payload
                )
                response.raise_for_status()
                result = response.json()
                content = result["choices"][0]["message"]["content"]

                if intake_mode and self.intake_context:
                    self.intake_context.conversation_history.append({
                        "role": "assistant",
                        "content": content
                    })
                    self.intake_context.questions_asked += 1
                    self._extract_fields_from_conversation()
                else:
                    self.conversation_history.append({
                        "role": "assistant",
                        "content": content
                    })

                yield content

    async def _stream_copilot_response(
        self,
        messages: List[Dict],
        stream: bool
    ) -> AsyncGenerator[str, None]:
        """Stream copilot response with tool calling support."""
        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        # Merge custom tools with Kimi built-in tools ($web_search)
        tools = self._get_copilot_tools()
        tools.extend(get_builtin_tools("chat"))

        payload = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "max_tokens": settings.kimi_max_output_tokens,
            "tools": tools,
            "tool_choice": "auto",
            "thinking": {"type": "disabled"},
        }

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        url = f"{api_base}/chat/completions"

        async with httpx.AsyncClient(timeout=120.0) as client:
            full_response = ""
            tool_calls_data: List[Dict] = []

            async with client.stream("POST", url, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    error_body = await response.aread()
                    logger.error(f"API error: {response.status_code} - {error_body.decode()}")
                    yield "I encountered an error. Please try again."
                    return

                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue

                    data = line[6:]
                    if data == "[DONE]":
                        break

                    try:
                        chunk = json.loads(data)
                        delta = chunk.get("choices", [{}])[0].get("delta", {})

                        if "content" in delta and delta["content"]:
                            content = delta["content"]
                            full_response += content
                            yield content

                        if "tool_calls" in delta:
                            for tc in delta["tool_calls"]:
                                idx = tc.get("index", 0)
                                while len(tool_calls_data) <= idx:
                                    tool_calls_data.append({
                                        "id": "",
                                        "type": "function",
                                        "function": {"name": "", "arguments": ""}
                                    })
                                if "id" in tc:
                                    tool_calls_data[idx]["id"] = tc["id"]
                                if "function" in tc:
                                    if "name" in tc["function"]:
                                        tool_calls_data[idx]["function"]["name"] = tc["function"]["name"]
                                    if "arguments" in tc["function"]:
                                        tool_calls_data[idx]["function"]["arguments"] += tc["function"]["arguments"]

                    except json.JSONDecodeError:
                        continue

            # Separate built-in tool calls ($web_search) from custom tool calls.
            # Built-in tools are executed server-side by Moonshot — we need to
            # send back an empty tool result so the API continues generation.
            builtin_tool_calls = [
                tc for tc in tool_calls_data
                if tc.get("id") and is_builtin_tool_call(tc["function"]["name"])
            ]
            custom_tool_calls = [
                tc for tc in tool_calls_data
                if tc.get("id") and not is_builtin_tool_call(tc["function"]["name"])
            ]

            if builtin_tool_calls:
                # Handle built-in tools: send back assistant + empty tool results
                # then stream the enriched follow-up response
                async for token in self._handle_builtin_tool_follow_up(
                    client, url, headers, messages, full_response,
                    builtin_tool_calls, custom_tool_calls
                ):
                    yield token
            elif custom_tool_calls:
                assistant_msg = {
                    "role": "assistant",
                    "content": full_response,
                    "tool_calls": custom_tool_calls
                }
                self.conversation_history.append(assistant_msg)
                await self._save_message_to_db(assistant_msg)
                messages.append(assistant_msg)

                async for token in self._handle_tool_calls(
                    client, url, headers, custom_tool_calls, messages
                ):
                    yield token
            else:
                if full_response:
                    assistant_msg = {"role": "assistant", "content": full_response}
                    self.conversation_history.append(assistant_msg)
                    await self._save_message_to_db(assistant_msg)

                    # FALLBACK: Check if response contains tool-like patterns that weren't executed
                    # This handles cases where the LLM outputs text instead of using tool calling
                    parsed_tools = self._parse_tools_from_text(full_response)
                    if parsed_tools:
                        logger.info(f"Fallback: Parsed {len(parsed_tools)} tool calls from text output")
                        for tool_info in parsed_tools:
                            tool_name = tool_info.get("name")
                            tool_args = tool_info.get("arguments", {})

                            handler = self.tool_handlers.get(tool_name)
                            if handler:
                                logger.info(f"Fallback executing: {tool_name}")
                                section = tool_args.get("section_name") or tool_args.get("section_slug", "content")

                                if handler == self._handle_skill_tool:
                                    result = await handler(tool_args, tool_name=tool_name)
                                else:
                                    result = await handler(tool_args)

                                if result.get("success"):
                                    logger.info(f"Fallback saved section {section} successfully")
                                else:
                                    logger.error(f"Fallback update failed: {result.get('error')}")

    def _parse_tools_from_text(self, text: str) -> List[Dict[str, Any]]:
        """
        Parse tool calls from text when LLM outputs code-like patterns instead of using tools.

        Detects patterns like:
        - update_bp_section('section', 'content')
        - update_bp_section("section", "content")
        - Markdown code blocks with tool calls
        """
        import re

        parsed_tools = []

        # Pattern 1: Python-like function calls
        # update_bp_section('financials', 'content here...')
        pattern1 = r"update_bp_section\s*\(\s*['\"](\w+)['\"]\s*,\s*['\"](.+?)['\"]\s*\)"

        # Pattern 2: Look for section content after phrases like "I will update..."
        # and capture the section name and content block
        section_names = ["executive_summary", "problem_solution", "market_analysis",
                        "business_model", "go_to_market", "team", "financials", "funding_request"]

        # Try pattern 1 first (explicit function calls in text)
        matches = re.findall(pattern1, text, re.DOTALL | re.IGNORECASE)
        for match in matches:
            section_name, content = match
            section_name = section_name.lower().replace("-", "_")
            if section_name in section_names:
                parsed_tools.append({
                    "name": "update_bp_section",
                    "arguments": {
                        "section_name": section_name,
                        "content": content.replace("\\n", "\n")
                    }
                })

        # Pattern 2: Detect "Executing update_bp_section..." without actual tool call
        # and look for the content that should have been saved
        if "Executing update_bp_section" in text and not parsed_tools:
            # Try to find the section and content from context
            for section in section_names:
                # Look for markdown content blocks before the "Executing" text
                section_pattern = rf"(?:^|\n)#+\s*{section.replace('_', ' ').title()}.*?\n([\s\S]+?)(?=\n#+|\nExecuting|$)"
                section_match = re.search(section_pattern, text, re.IGNORECASE)
                if section_match:
                    content = section_match.group(1).strip()
                    if len(content) > 50:  # Only if substantial content
                        parsed_tools.append({
                            "name": "update_bp_section",
                            "arguments": {
                                "section_name": section,
                                "content": content
                            }
                        })
                        break

        return parsed_tools

    async def _handle_builtin_tool_follow_up(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: Dict[str, str],
        messages: List[Dict],
        assistant_content: str,
        builtin_tool_calls: List[Dict],
        custom_tool_calls: List[Dict],
    ) -> AsyncGenerator[str, None]:
        """
        Handle Kimi built-in tool follow-up (e.g. $web_search).

        Moonshot's built-in tools are executed server-side, but the client
        must still send back the assistant message + empty tool results
        so the API can generate the enriched follow-up response.
        """
        all_tool_calls = builtin_tool_calls + custom_tool_calls

        # Build follow-up messages
        follow_up_messages = list(messages)
        follow_up_messages.append({
            "role": "assistant",
            "content": assistant_content or "",
            "tool_calls": all_tool_calls,
        })

        # Add empty tool results for built-in tools
        for tc in builtin_tool_calls:
            follow_up_messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": tc["function"]["name"],
                "content": "",
            })

        # Execute custom tool calls and add their results
        if custom_tool_calls:
            for tc in custom_tool_calls:
                tool_name = tc["function"]["name"]
                try:
                    arguments = json.loads(tc["function"]["arguments"])
                except json.JSONDecodeError:
                    arguments = {}

                logger.info(f"Executing tool: {tool_name} with args: {arguments}")

                if tool_name in self.tool_handlers:
                    handler = self.tool_handlers[tool_name]
                    if handler == self._handle_skill_tool:
                        result = await handler(arguments, tool_name=tool_name)
                    else:
                        result = await handler(arguments)
                else:
                    registry = get_skill_registry()
                    if registry.get_skill_for_tool(tool_name):
                        result = await self._handle_skill_tool(arguments, tool_name=tool_name)
                    else:
                        result = {"error": f"Unknown tool: {tool_name}"}

                follow_up_messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "name": tool_name,
                    "content": json.dumps(result),
                })

        # Send follow-up using proper Kimi format:
        # assistant message with tool_calls + tool role messages
        logger.info(f"Built-in tool follow-up: {len(follow_up_messages)} messages, "
                     f"{len(builtin_tool_calls)} builtin, {len(custom_tool_calls)} custom")

        # Include only save-related tools in the follow-up (not research tools)
        # so the LLM can call update_section after getting search results,
        # but won't loop on research.
        save_tools = [
            t for t in self._get_copilot_tools()
            if t.get("function", {}).get("name") in ("update_section", "read_bp_structure")
        ]
        follow_up_payload = {
            "model": settings.kimi_model,
            "messages": follow_up_messages,
            "stream": True,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "max_tokens": settings.kimi_max_output_tokens,
            "thinking": {"type": "disabled"},
        }
        if save_tools:
            follow_up_payload["tools"] = save_tools
            follow_up_payload["tool_choice"] = "auto"

        full_follow_up = ""
        follow_up_tool_calls: List[Dict] = []
        async with client.stream("POST", url, json=follow_up_payload, headers=headers) as response:
            if response.status_code != 200:
                error_body = await response.aread()
                logger.error(f"Built-in tool follow-up error: {response.status_code} - {error_body.decode()}")
                yield "I encountered an error processing the search results. Please try again."
                return

            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    choice = chunk.get("choices", [{}])[0]
                    delta = choice.get("delta", {})
                    finish = choice.get("finish_reason")

                    if "content" in delta and delta["content"]:
                        content = delta["content"]
                        full_follow_up += content
                        yield content

                    if "tool_calls" in delta:
                        for tc in delta["tool_calls"]:
                            idx = tc.get("index", 0)
                            while len(follow_up_tool_calls) <= idx:
                                follow_up_tool_calls.append({
                                    "id": "",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""}
                                })
                            if "id" in tc:
                                follow_up_tool_calls[idx]["id"] = tc["id"]
                            if "function" in tc:
                                if "name" in tc["function"]:
                                    follow_up_tool_calls[idx]["function"]["name"] = tc["function"]["name"]
                                if "arguments" in tc["function"]:
                                    follow_up_tool_calls[idx]["function"]["arguments"] += tc["function"]["arguments"]

                    if finish:
                        logger.info(f"Built-in follow-up finish_reason: {finish}")

                except json.JSONDecodeError:
                    continue

        # Filter to valid custom tool calls from the follow-up
        follow_up_custom = [
            tc for tc in follow_up_tool_calls
            if tc.get("id") and not is_builtin_tool_call(tc["function"]["name"])
        ]

        logger.info(f"Built-in follow-up result: {len(full_follow_up)} chars content, "
                     f"{len(follow_up_custom)} custom tool calls from follow-up")

        if follow_up_custom:
            # Execute custom tool calls returned by the follow-up
            for tc in follow_up_custom:
                tool_name = tc["function"]["name"]
                try:
                    arguments = json.loads(tc["function"]["arguments"])
                except json.JSONDecodeError:
                    arguments = {}

                logger.info(f"Executing follow-up tool: {tool_name} with args: {arguments}")

                if tool_name in self.tool_handlers:
                    handler = self.tool_handlers[tool_name]
                    if handler == self._handle_skill_tool:
                        result = await handler(arguments, tool_name=tool_name)
                    else:
                        result = await handler(arguments)
                else:
                    registry = get_skill_registry()
                    if registry.get_skill_for_tool(tool_name):
                        result = await self._handle_skill_tool(arguments, tool_name=tool_name)
                    else:
                        result = {"error": f"Unknown tool: {tool_name}"}

                section = arguments.get("section_slug", "content")
                if result.get("success"):
                    full_follow_up += f"\n\n[Saved {section} section successfully.]"
                    logger.info(f"Saved section {section} successfully")
                else:
                    logger.error(f"Follow-up tool {tool_name} failed: {result.get('error')}")

        if full_follow_up:
            # Don't include tool_calls in saved message — results are already
            # processed inline. Including them would break the next Kimi API call
            # (it requires matching tool result messages for every tool_call).
            assistant_msg = {"role": "assistant", "content": full_follow_up}
            self.conversation_history.append(assistant_msg)
            await self._save_message_to_db(assistant_msg)

    async def _handle_tool_calls(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: Dict[str, str],
        tool_calls: List[Dict],
        messages: List[Dict]
    ) -> AsyncGenerator[str, None]:
        """Execute tool calls and get final response."""
        tool_results = []

        for tool_call in tool_calls:
            tool_name = tool_call["function"]["name"]
            tool_id = tool_call.get("id", "")

            try:
                arguments = json.loads(tool_call["function"]["arguments"])
            except json.JSONDecodeError:
                arguments = {}

            logger.info(f"Executing tool: {tool_name} with args: {arguments}")

            if tool_name in self.tool_handlers:
                handler = self.tool_handlers[tool_name]
                if handler == self._handle_skill_tool:
                    result = await handler(arguments, tool_name=tool_name)
                else:
                    result = await handler(arguments)
            else:
                # Try skills registry as fallback
                registry = get_skill_registry()
                if registry.get_skill_for_tool(tool_name):
                    result = await self._handle_skill_tool(arguments, tool_name=tool_name)
                else:
                    result = {"error": f"Unknown tool: {tool_name}"}

            tool_results.append({
                "tool_name": tool_name,
                "tool_id": tool_id,
                "result": result
            })

            tool_msg = {
                "role": "tool",
                "tool_call_id": tool_id,
                "name": tool_name,
                "content": json.dumps(result)
            }
            messages.append(tool_msg)
            self.conversation_history.append(tool_msg)
            await self._save_message_to_db(tool_msg)

        # Get final response - build clean messages without tool_calls in assistant message
        # Kimi API may have issues with tool_calls in follow-up requests
        logger.debug(f"_handle_tool_calls: {len(messages)} input messages")
        clean_messages = []
        for msg in messages:
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                # For the assistant message that triggered tools, just include text content
                clean_msg = {
                    "role": "assistant",
                    "content": msg.get("content", "") or f"I will now execute the requested actions."
                }
                clean_messages.append(clean_msg)
                # Add tool results as user messages for Kimi compatibility
                for tr in tool_results:
                    clean_messages.append({
                        "role": "user",
                        "content": f"[Tool Result for {tr['tool_name']}]: {json.dumps(tr['result'])}"
                    })
            elif msg.get("role") == "tool":
                # Skip tool messages - we've converted them above
                continue
            else:
                clean_messages.append(msg)

        # Determine if the original request was about saving/updating content
        # If so, include save tools. Otherwise, force text-only response.
        original_user_msg = ""
        for msg in reversed(messages):
            if msg.get("role") == "user" and not msg.get("content", "").startswith("[Tool Result"):
                original_user_msg = msg.get("content", "").lower()
                break

        is_write_request = any(kw in original_user_msg for kw in [
            "write", "generate", "create", "update", "improve", "rewrite",
            "draft", "add", "expand", "revise", "save"
        ])

        payload = {
            "model": settings.kimi_model,
            "messages": clean_messages,
            "stream": True,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "max_tokens": settings.kimi_max_output_tokens,
            "thinking": {"type": "disabled"},
        }

        if is_write_request:
            # Include save-related tools so LLM can save generated content
            save_tools = [
                t for t in self._get_copilot_tools()
                if t.get("function", {}).get("name") in ("update_section", "read_bp_structure")
            ]
            if save_tools:
                payload["tools"] = save_tools
                payload["tool_choice"] = "auto"
        # For read/question requests, no tools — force a text answer

        logger.debug(f"Follow-up: is_write={is_write_request}, {len(clean_messages)} messages")

        try:
            async with client.stream("POST", url, json=payload, headers=headers) as response:
                if response.status_code != 200:
                    error_body = await response.aread()
                    logger.error(f"Follow-up API error: {response.status_code} - {error_body.decode()}")
                    # Yield a success message based on tool results instead of failing
                    success_tools = [tr for tr in tool_results if tr['result'].get('success')]
                    if success_tools:
                        summary = f"I've successfully updated the following: " + ", ".join(
                            [tr['result'].get('section', tr['tool_name']) for tr in success_tools]
                        ) + ". The changes have been saved to your business plan."
                        yield summary
                        assistant_msg = {"role": "assistant", "content": summary}
                        self.conversation_history.append(assistant_msg)
                        await self._save_message_to_db(assistant_msg)
                    return

                full_response = ""
                followup_tc_data: List[Dict] = []

                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue

                    data = line[6:]
                    if data == "[DONE]":
                        break

                    try:
                        chunk = json.loads(data)
                        choice = chunk.get("choices", [{}])[0]
                        delta = choice.get("delta", {})

                        if "content" in delta and delta["content"]:
                            full_response += delta["content"]
                            yield delta["content"]

                        if "tool_calls" in delta:
                            for tc in delta["tool_calls"]:
                                idx = tc.get("index", 0)
                                while len(followup_tc_data) <= idx:
                                    followup_tc_data.append({
                                        "id": "",
                                        "type": "function",
                                        "function": {"name": "", "arguments": ""}
                                    })
                                if "id" in tc:
                                    followup_tc_data[idx]["id"] = tc["id"]
                                if "function" in tc:
                                    if "name" in tc["function"]:
                                        followup_tc_data[idx]["function"]["name"] = tc["function"]["name"]
                                    if "arguments" in tc["function"]:
                                        followup_tc_data[idx]["function"]["arguments"] += tc["function"]["arguments"]
                    except json.JSONDecodeError:
                        continue

                logger.debug(f"Follow-up done: {len(full_response)} chars, "
                             f"{len(followup_tc_data)} tool calls")

                # Execute any tool calls from the follow-up
                followup_custom = [
                    tc for tc in followup_tc_data
                    if tc.get("id") and not is_builtin_tool_call(tc["function"]["name"])
                ]

                if followup_custom:
                    logger.info(f"Follow-up returned {len(followup_custom)} custom tool calls")
                    for tc in followup_custom:
                        tool_name = tc["function"]["name"]
                        try:
                            arguments = json.loads(tc["function"]["arguments"])
                        except json.JSONDecodeError:
                            arguments = {}

                        logger.info(f"Executing follow-up tool: {tool_name} with args: {arguments}")

                        if tool_name in self.tool_handlers:
                            handler = self.tool_handlers[tool_name]
                            if handler == self._handle_skill_tool:
                                result = await handler(arguments, tool_name=tool_name)
                            else:
                                result = await handler(arguments)
                        else:
                            registry = get_skill_registry()
                            if registry.get_skill_for_tool(tool_name):
                                result = await self._handle_skill_tool(arguments, tool_name=tool_name)
                            else:
                                result = {"error": f"Unknown tool: {tool_name}"}

                        section = arguments.get("section_slug", "content")
                        if result.get("success"):
                            full_response += f"\n\n[Saved {section} section successfully.]"
                            logger.info(f"Saved section {section} successfully")
                        else:
                            logger.error(f"Follow-up tool {tool_name} failed: {result.get('error')}")

                if full_response:
                    # Don't include tool_calls — results are already processed inline
                    assistant_msg = {"role": "assistant", "content": full_response}
                    self.conversation_history.append(assistant_msg)
                    await self._save_message_to_db(assistant_msg)

        except Exception as e:
            logger.error(f"Follow-up API exception: {e}")
            # Still provide feedback on successful tool executions
            success_tools = [tr for tr in tool_results if tr['result'].get('success')]
            if success_tools:
                summary = f"I've completed the following actions: " + ", ".join(
                    [tr['result'].get('section', tr['tool_name']) for tr in success_tools]
                ) + ". Your business plan has been updated."
                yield summary

    # Tool handlers
    async def _handle_update_section(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle update_bp_section tool call (legacy alias → delegates to Neo4jSkill)."""
        logger.info(f"_handle_update_section called with args: {args}")

        if not self.bp_context:
            logger.warning("No business plan context available")
            return {"error": "No business plan context available."}

        section_name = args.get("section_name")
        content = args.get("content")

        if not section_name or not content:
            return {"error": "Missing section_name or content"}

        # Store in local context
        self.bp_context.generated_content[section_name] = content

        # Delegate to Neo4jSkill via registry
        if self.bp_context.business_plan_id:
            return await self._handle_skill_tool(
                {
                    "bp_id": self.bp_context.business_plan_id,
                    "section_slug": section_name,
                    "content": content,
                },
                tool_name="update_section",
            )

        return {
            "success": True,
            "section": section_name,
            "message": f"Updated {section_name} section (local only — no BP ID)",
        }

    async def _handle_get_status(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle get_bp_status tool call."""
        if not self.bp_context:
            return {"status": "no_context", "message": "No business plan is being worked on."}

        return {
            "entrepreneur_id": self.bp_context.entrepreneur_id,
            "business_plan_id": self.bp_context.business_plan_id,
            "company_name": self.bp_context.company_name,
            "industry": self.bp_context.industry,
            "completed_sections": list(self.bp_context.generated_content.keys()),
            "status": "in_progress" if self.bp_context.generated_content else "new"
        }

    async def _handle_request_research(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle request_research tool call → delegates to ResearchSkill."""
        topics = args.get("topics", [])
        industry = self.bp_context.industry if self.bp_context else "general"
        company_name = self.bp_context.company_name if self.bp_context else "Company"
        gaps = topics if isinstance(topics, list) else [str(topics)]

        return await self._handle_skill_tool(
            {"industry": industry, "company_name": company_name, "gaps": gaps},
            tool_name="conduct_market_research",
        )

    async def _handle_trigger_data_gathering(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle trigger_data_gathering tool call → triggers orchestrator."""
        if self._on_trigger_data_gathering:
            await self._on_trigger_data_gathering()
            return {"success": True, "message": "Data gathering workflow triggered"}

        # Fallback: try research skill directly
        if self.bp_context and self.bp_context.industry:
            return await self._handle_skill_tool(
                {"industry": self.bp_context.industry, "company_name": self.bp_context.company_name or "Company"},
                tool_name="conduct_market_research",
            )

        return {"success": False, "message": "Data gathering callback not registered and no context available"}

    # Persistence
    async def _save_message_to_db(self, message: Dict[str, Any]) -> None:
        """Save message to Neo4j."""
        if not self._conversation_id:
            return

        try:
            from app.services.conversation_service import conversation_service

            tool_calls_str = None
            if message.get("tool_calls"):
                tool_calls_str = json.dumps(message["tool_calls"])

            await conversation_service.add_message(
                conversation_id=self._conversation_id,
                role=message["role"],
                content=message.get("content", ""),
                tool_name=message.get("name"),
                tool_call_id=message.get("tool_call_id"),
                tool_calls=tool_calls_str,
            )
        except Exception as e:
            logger.error(f"Failed to save message to DB: {e}")

    # ── Context Window Management ──────────────────────────────────

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Rough token estimate: ~4 chars per token for English text."""
        if not text:
            return 0
        return len(text) // 3  # slightly conservative (3 chars/token)

    def _estimate_message_tokens(self, msg: dict) -> int:
        """Estimate token count for a single message."""
        tokens = 4  # message overhead (role, formatting)
        tokens += self._estimate_tokens(msg.get("content", "") or "")
        if msg.get("tool_calls"):
            tc = msg["tool_calls"]
            tokens += self._estimate_tokens(json.dumps(tc) if isinstance(tc, (list, dict)) else str(tc))
        return tokens

    def _trim_history_to_fit(
        self,
        system_prompt: str,
        max_context_tokens: int = 0,
    ) -> list:
        """
        Build a messages list that fits within the context window.

        Strategy:
        1. Always keep system prompt + last N messages (recent context)
        2. If history is too long, drop oldest messages (keeping first user msg for context)
        3. Never drop the most recent 6 messages (3 turns minimum)

        Returns the trimmed messages list: [system, ...history].
        """
        if not max_context_tokens:
            max_context_tokens = settings.kimi_model_context_window

        # Reserve tokens for output
        available = max_context_tokens - settings.kimi_max_output_tokens

        system_tokens = self._estimate_message_tokens({"content": system_prompt})
        available -= system_tokens

        if not self.conversation_history:
            return [{"role": "system", "content": system_prompt}]

        # Calculate tokens for all messages
        msg_tokens = [(msg, self._estimate_message_tokens(msg)) for msg in self.conversation_history]
        total_tokens = sum(t for _, t in msg_tokens)

        if total_tokens <= available:
            # Everything fits
            return [{"role": "system", "content": system_prompt}, *self.conversation_history]

        # Need to trim — keep first message (initial context) and last N messages
        MIN_RECENT = 6  # keep at least 3 turns (user+assistant pairs)
        recent_count = min(MIN_RECENT, len(msg_tokens))

        # Always include recent messages
        recent_msgs = msg_tokens[-recent_count:]
        recent_tokens = sum(t for _, t in recent_msgs)

        if recent_tokens > available:
            # Even recent messages don't fit — just take as many recent as possible
            trimmed = []
            running = 0
            for msg, tok in reversed(msg_tokens):
                if running + tok > available:
                    break
                trimmed.insert(0, msg)
                running += tok
            logger.warning(f"Context heavily trimmed: {len(self.conversation_history)} → {len(trimmed)} messages")
            return [{"role": "system", "content": system_prompt}, *trimmed]

        # Fill remaining budget with older messages (from the start)
        remaining = available - recent_tokens
        older_msgs = msg_tokens[:-recent_count] if recent_count < len(msg_tokens) else []

        kept_older = []
        for msg, tok in older_msgs:
            if remaining < tok:
                break
            kept_older.append(msg)
            remaining -= tok

        trimmed = kept_older + [m for m, _ in recent_msgs]
        if len(trimmed) < len(self.conversation_history):
            logger.info(f"Context trimmed: {len(self.conversation_history)} → {len(trimmed)} messages "
                        f"(~{total_tokens} → ~{total_tokens - sum(t for _, t in msg_tokens if _ not in [m for m in trimmed])} tokens)")

        return [{"role": "system", "content": system_prompt}, *trimmed]

    async def load_conversation_history(self, conversation_id: str) -> bool:
        """Load conversation history from Neo4j."""
        try:
            from app.services.conversation_service import conversation_service

            messages = await conversation_service.get_messages_for_api(conversation_id)

            # Always set the conversation_id so new messages can be saved
            self._conversation_id = conversation_id

            if messages:
                self.conversation_history = []
                for msg in messages:
                    history_msg = {
                        "role": msg["role"],
                        "content": msg["content"],
                    }
                    if msg.get("tool_calls"):
                        try:
                            history_msg["tool_calls"] = json.loads(msg["tool_calls"])
                        except (json.JSONDecodeError, TypeError):
                            history_msg["tool_calls"] = msg["tool_calls"]
                    if msg.get("tool_call_id"):
                        history_msg["tool_call_id"] = msg["tool_call_id"]
                    if msg.get("name"):
                        history_msg["name"] = msg["name"]

                    self.conversation_history.append(history_msg)

                logger.info(f"Loaded {len(self.conversation_history)} messages for conversation {conversation_id}")
                return True
            else:
                logger.info(f"No messages found for conversation {conversation_id}, but conversation_id set for new messages")
                return False
        except Exception as e:
            logger.error(f"Failed to load conversation history: {e}")
        return False

    # State export
    def get_state(self) -> dict:
        """Get current agent state."""
        state = {
            "mode": self.mode.value,
            "entrepreneur_id": self._entrepreneur_id,
            "business_plan_id": self._business_plan_id,
        }

        if self.bp_context:
            state.update({
                "company_name": self.bp_context.company_name,
                "industry": self.bp_context.industry,
                "completed_sections": list(self.bp_context.generated_content.keys()),
            })

        if self.intake_context:
            state["intake_fields"] = self.intake_context.gathered_fields

        return state


def create_user_interface_agent() -> UserInterfaceAgent:
    """Factory function to create UserInterfaceAgent."""
    return UserInterfaceAgent()


# Singleton for backwards compatibility
user_interface_agent = UserInterfaceAgent()
