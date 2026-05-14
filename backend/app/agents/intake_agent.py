"""
Intake Agent - Conversational intake for minimal entrepreneur effort.

This agent handles:
- Gathering essential business information through conversation
- Minimal questioning strategy (3-5 focused questions)
- Option-based responses for easier input
- Field confidence tracking
"""

from typing import Optional, Dict, Any, List, AsyncGenerator
from dataclasses import dataclass, field
import logging
import json
import httpx

from app.agents.base import BaseAgent, AgentState
from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class IntakeContext:
    """Context for intake conversation."""
    entrepreneur_id: Optional[str] = None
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


class IntakeAgent(BaseAgent):
    """
    Conversational intake agent for gathering business information.

    Strategy: 3-5 focused questions maximum, with option-based responses.
    """

    name = "intake_agent"
    description = "Conversational agent for gathering business plan information"

    # Essential fields that must be gathered
    ESSENTIAL_FIELDS = [
        "business_description",
        "industry",
        "business_model",
        "bp_purpose"
    ]

    # Optional fields to gather if possible
    OPTIONAL_FIELDS = [
        "funding_target",
        "current_stage",
        "target_customer",
        "pricing_model",
        "future_outlook"
    ]

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.kimi_api_key = settings.kimi_api_key
        self.context: Optional[IntakeContext] = None

    def validate_input(self, state: AgentState) -> bool:
        """Intake agent can start with minimal state."""
        return True

    async def process(self, state: AgentState) -> AgentState:
        """Process intake - not used directly, use chat methods instead."""
        state["current_step"] = self.name
        state["step_history"] = state.get("step_history", []) + [self.name]
        return state

    def start_intake(self, entrepreneur_id: Optional[str] = None) -> IntakeContext:
        """Start a new intake conversation."""
        self.context = IntakeContext(
            entrepreneur_id=entrepreneur_id
        )
        return self.context

    async def chat(
        self,
        message: str,
        stream: bool = True
    ) -> AsyncGenerator[str, None]:
        """Process a message in the intake conversation."""
        if not self.context:
            self.context = IntakeContext()

        # Add user message to history
        self.context.conversation_history.append({
            "role": "user",
            "content": message
        })

        # Build intake prompt
        prompt = self._build_intake_prompt()

        # Get AI response
        if self.kimi_api_key:
            async for token in self._get_ai_response(prompt, stream):
                yield token
        else:
            yield self._get_fallback_response()

    async def _get_ai_response(
        self,
        prompt: str,
        stream: bool
    ) -> AsyncGenerator[str, None]:
        """Get AI response for intake."""
        # Determine API
        api_base = settings.kimi_api_base
        api_key = self.kimi_api_key
        model = settings.kimi_model

        messages = [
            {"role": "system", "content": prompt},
            *self.context.conversation_history
        ]

        payload = {
            "model": model,
            "messages": messages,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 1000,
            "stream": stream
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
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

                # Update context
                self.context.conversation_history.append({
                    "role": "assistant",
                    "content": full_response
                })
                self.context.questions_asked += 1

                # Extract fields from response
                self._extract_fields_from_conversation()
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
                self.context.conversation_history.append({
                    "role": "assistant",
                    "content": content
                })
                self.context.questions_asked += 1
                self._extract_fields_from_conversation()
                yield content

    def _build_intake_prompt(self) -> str:
        """Build the intake system prompt."""
        gathered = self.context.gathered_fields
        remaining = [f for f in self.ESSENTIAL_FIELDS if f not in gathered]
        questions_left = self.context.max_questions - self.context.questions_asked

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

Be friendly, professional, and focused. Don't overwhelm with too many questions."""

    def _get_fallback_response(self) -> str:
        """Get fallback response when AI is unavailable."""
        if not self.context.gathered_fields:
            return (
                "Let's get started with your business plan! "
                "Can you tell me briefly about your business? What does it do?"
            )

        missing = [f for f in self.ESSENTIAL_FIELDS if f not in self.context.gathered_fields]
        if missing:
            field = missing[0]
            questions = {
                "industry": "What industry or sector is your business in?",
                "business_model": "How does (or will) your business make money?",
                "bp_purpose": "What's the main purpose of this business plan? (e.g., seeking funding, strategic planning)"
            }
            return questions.get(field, f"Can you tell me about your {field.replace('_', ' ')}?")

        return (
            "Great! I have the essential information. "
            "Would you like to add more details, or shall we proceed to generating your business plan?"
        )

    def _extract_fields_from_conversation(self) -> None:
        """Extract gathered fields from conversation history."""
        if not self.context or not self.context.conversation_history:
            return

        # Build extraction prompt
        history = "\n".join([
            f"{m['role'].upper()}: {m['content']}"
            for m in self.context.conversation_history
        ])

        # Simple extraction - in production, use AI for this
        text = history.lower()

        # Extract industry hints
        industries = [
            "technology", "tech", "saas", "software", "healthcare", "health",
            "finance", "fintech", "retail", "e-commerce", "ecommerce",
            "manufacturing", "food", "restaurant", "education", "edtech",
            "real estate", "logistics", "transportation", "media", "entertainment"
        ]

        for ind in industries:
            if ind in text and "industry" not in self.context.gathered_fields:
                self.context.gathered_fields["industry"] = ind
                self.context.field_confidence["industry"] = {
                    "value": ind,
                    "confidence": 0.7,
                    "source": "conversation_extraction"
                }
                break

        # Extract business model hints
        models = ["subscription", "marketplace", "saas", "b2b", "b2c", "freemium", "licensing"]
        for model in models:
            if model in text and "business_model" not in self.context.gathered_fields:
                self.context.gathered_fields["business_model"] = model
                self.context.field_confidence["business_model"] = {
                    "value": model,
                    "confidence": 0.6,
                    "source": "conversation_extraction"
                }
                break

        # Extract purpose hints
        purposes = ["funding", "investor", "investment", "seed", "series", "planning", "strategy"]
        for purpose in purposes:
            if purpose in text and "bp_purpose" not in self.context.gathered_fields:
                bp_purpose = "funding" if purpose in ["funding", "investor", "investment", "seed", "series"] else "planning"
                self.context.gathered_fields["bp_purpose"] = bp_purpose
                self.context.field_confidence["bp_purpose"] = {
                    "value": bp_purpose,
                    "confidence": 0.65,
                    "source": "conversation_extraction"
                }
                break

    def has_minimum_required(self) -> bool:
        """Check if minimum required fields are gathered."""
        if not self.context:
            return False

        required = ["business_description", "industry", "business_model", "bp_purpose"]
        return all(f in self.context.gathered_fields for f in required)

    def confirm_and_complete(self) -> IntakeBrief:
        """Complete intake and return summary."""
        if not self.context:
            return IntakeBrief(
                missing_fields=self.ESSENTIAL_FIELDS.copy()
            )

        gathered = self.context.gathered_fields
        confidence = self.context.field_confidence

        brief = IntakeBrief(
            business_description=gathered.get("business_description", ""),
            industry=gathered.get("industry", ""),
            business_model=gathered.get("business_model", ""),
            bp_purpose=gathered.get("bp_purpose", ""),
            funding_target=gathered.get("funding_target"),
            current_stage=gathered.get("current_stage"),
            target_customer=gathered.get("target_customer"),
            pricing_model=gathered.get("pricing_model"),
            future_outlook=gathered.get("future_outlook"),
            confidence_scores={
                k: v.get("confidence", 0.5)
                for k, v in confidence.items()
            },
            missing_fields=[
                f for f in self.ESSENTIAL_FIELDS
                if f not in gathered
            ]
        )

        return brief

    def skip_intake(self) -> IntakeBrief:
        """Skip intake with minimal defaults."""
        return IntakeBrief(
            business_description="User skipped intake",
            industry="general",
            business_model="to_be_determined",
            bp_purpose="internal",
            missing_fields=[]
        )

    def get_context_dict(self) -> Dict[str, Any]:
        """Get context as dictionary for state updates."""
        if not self.context:
            return {}

        brief = self.confirm_and_complete()
        return {
            "intake_brief": {
                "business_description": brief.business_description,
                "industry": brief.industry,
                "business_model": brief.business_model,
                "bp_purpose": brief.bp_purpose,
                "funding_target": brief.funding_target,
                "current_stage": brief.current_stage,
                "target_customer": brief.target_customer,
            },
            "business_context": self.context.gathered_fields,
            "field_confidence": self.context.field_confidence
        }
