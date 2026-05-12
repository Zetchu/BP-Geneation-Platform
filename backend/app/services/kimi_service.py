"""
Kimi 2.5 Service - AI-powered Business Plan Agent.

This service integrates with Moonshot's Kimi API to provide:
- Natural language understanding for business plan development
- Tool calling for content generation
- Streaming responses for real-time interaction
"""

from typing import Optional, Dict, Any, List, AsyncGenerator, Callable
from dataclasses import dataclass, field
import json
import logging
import httpx

from app.core.config import settings
from app.skills.kimi_builtin_skill import get_builtin_tools, is_builtin_tool_call

logger = logging.getLogger(__name__)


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


class KimiService:
    """
    Kimi K2.5 integration service for Business Plan generation.
    Uses Moonshot AI's Kimi K2.5 model exclusively.
    """

    CUSTOM_TOOLS = [
        {
            "type": "function",
            "function": {
                "name": "update_bp_section",
                "description": "Update a section of the business plan with new content",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "section_name": {
                            "type": "string",
                            "enum": ["executive_summary", "problem_solution", "market_analysis",
                                    "business_model", "go_to_market", "team", "financials", "funding_request"],
                            "description": "The section to update"
                        },
                        "content": {
                            "type": "string",
                            "description": "The markdown content for the section"
                        }
                    },
                    "required": ["section_name", "content"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "get_bp_status",
                "description": "Get the current status of the business plan",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            }
        }
    ]

    def __init__(self, api_key: Optional[str] = None, api_base: Optional[str] = None):
        self.provider = "kimi"
        self.api_key = api_key or settings.kimi_api_key
        self.api_base = api_base or settings.kimi_api_base
        self.model = settings.kimi_model
        self._api_verified = False

        self.context: Optional[BusinessPlanContext] = None
        self.conversation_history: List[Dict[str, str]] = []
        self.tool_handlers: Dict[str, Callable] = {}
        self._conversation_id: Optional[str] = None
        self._register_tool_handlers()

    async def verify_api_key(self) -> bool:
        """Verify the API key is valid."""
        if self._api_verified:
            return True

        if not self.api_key:
            return False

        url = f"{self.api_base}/models"
        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, headers=headers)
                if response.status_code == 200:
                    self._api_verified = True
                    return True
                else:
                    logger.error(f"Kimi API verification failed: {response.status_code}")
        except Exception as e:
            logger.error(f"Error verifying API key: {e}")

        return False

    def _register_tool_handlers(self):
        """Register handlers for custom tools."""
        self.tool_handlers = {
            "update_bp_section": self._handle_update_section,
            "get_bp_status": self._handle_get_status,
        }

    def set_context(self, context: BusinessPlanContext):
        """Set the business plan context for the conversation."""
        self.context = context

    def clear_history(self):
        """Clear conversation history."""
        self.conversation_history = []
        self._conversation_id = None

    def set_conversation_id(self, conversation_id: Optional[str]):
        """Set the current conversation ID for persistence."""
        self._conversation_id = conversation_id

    def get_conversation_id(self) -> Optional[str]:
        """Get the current conversation ID."""
        return self._conversation_id

    async def load_conversation_history(self, conversation_id: str) -> bool:
        """Load conversation history from Neo4j."""
        try:
            from app.services.conversation_service import conversation_service

            messages = await conversation_service.get_messages_for_api(conversation_id)
            if messages:
                self.conversation_history = []
                for msg in messages:
                    # Reconstruct message for history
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

                self._conversation_id = conversation_id
                logger.info(f"Loaded {len(self.conversation_history)} messages from conversation {conversation_id}")
                return True
        except Exception as e:
            logger.error(f"Failed to load conversation history: {e}")
        return False

    async def _save_message_to_db(self, message: Dict[str, Any]) -> None:
        """Save a message to Neo4j if conversation persistence is enabled."""
        if not self._conversation_id:
            return

        try:
            from app.services.conversation_service import conversation_service

            # Serialize tool_calls if present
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

    def _get_system_prompt(self) -> str:
        """Build the system prompt with business plan context."""
        base_prompt = """You are an AI Business Plan Assistant helping entrepreneurs create professional business plans.

Your capabilities:
1. **Understand Business Context**: Analyze the entrepreneur's business idea, industry, and goals
2. **Generate Content**: Create comprehensive business plan sections
3. **Provide Strategic Advice**: Offer insights on market positioning and growth strategies
4. **Update and Refine**: Iteratively improve the business plan based on feedback

IMPORTANT - Tool Usage:
When the user asks you to write, create, or generate content for a business plan section, you MUST:
1. First generate the content
2. Then ALWAYS call the `update_bp_section` tool to save the content

The available sections are:
- executive_summary
- problem_solution
- market_analysis
- business_model
- go_to_market
- team
- financials
- funding_request

Always use the tool to persist the content. Do not just display the content without saving it.

Guidelines:
- Ask clarifying questions to understand the business
- Explain your reasoning and suggestions
- Be proactive in suggesting improvements
- Keep responses concise but informative
- Use markdown formatting for clarity"""

        if self.context:
            context_info = f"""

Current Business Plan Context:
- Entrepreneur ID: {self.context.entrepreneur_id or 'New'}
- Company: {self.context.company_name or 'Not specified'}
- Industry: {self.context.industry or 'Not specified'}
- Description: {self.context.description or 'Not provided'}"""

            if self.context.generated_content:
                context_info += f"\n- Sections completed: {list(self.context.generated_content.keys())}"

            base_prompt += context_info

        return base_prompt

    def _build_tools_list(self) -> List[Dict]:
        """Build the tools list for the API request.

        Includes custom function tools and Kimi built-in tools
        (web_search, rethink) when using Moonshot as provider.
        """
        tools = self.CUSTOM_TOOLS.copy()
        tools.extend(get_builtin_tools("chat"))
        return tools

    async def chat(
        self,
        message: str,
        stream: bool = True,
        include_tools: bool = True,
    ) -> AsyncGenerator[str, None]:
        """Send a message and stream the response."""
        if not self.api_key:
            yield "I'm sorry, but the AI service is not configured. Please ensure the API key is set."
            return

        if not self._api_verified:
            is_valid = await self.verify_api_key()
            if not is_valid:
                yield (
                    "I'm having trouble connecting to the AI service. "
                    "Please check your configuration.\n\n"
                    "In the meantime, I can still help you understand the business plan process."
                )
                return

        user_msg = {"role": "user", "content": message}
        self.conversation_history.append(user_msg)
        await self._save_message_to_db(user_msg)

        messages = [
            {"role": "system", "content": self._get_system_prompt()},
            *self.conversation_history
        ]

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 4096,
        }

        if include_tools:
            payload["tools"] = self._build_tools_list()
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        url = f"{self.api_base}/chat/completions"

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                if stream:
                    async for token in self._stream_response(client, url, headers, payload):
                        yield token
                else:
                    response = await client.post(url, json=payload, headers=headers)
                    response.raise_for_status()
                    result = response.json()

                    if "choices" in result and len(result["choices"]) > 0:
                        choice = result["choices"][0]
                        if choice.get("message", {}).get("tool_calls"):
                            async for token in self._handle_tool_calls(
                                client, url, headers, choice["message"]["tool_calls"], messages
                            ):
                                yield token
                        else:
                            content = choice["message"].get("content", "")
                            self.conversation_history.append({"role": "assistant", "content": content})
                            yield content

        except httpx.HTTPStatusError as e:
            logger.error(f"Kimi API HTTP error: {e.response.status_code} - {e.response.text}")
            yield f"I encountered an error communicating with the AI service (HTTP {e.response.status_code}). Please try again."
        except Exception as e:
            logger.error(f"API error: {e}")
            yield "I encountered an unexpected error. Please try again."

    async def _stream_response(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
    ) -> AsyncGenerator[str, None]:
        """Stream the API response."""
        full_response = ""
        tool_calls_data: List[Dict] = []

        async with client.stream("POST", url, json=payload, headers=headers) as response:
            if response.status_code != 200:
                error_body = await response.aread()
                logger.error(f"API error: {response.status_code} - {error_body.decode()}")
                # Raise an HTTPStatusError so the caller can handle fallback
                raise httpx.HTTPStatusError(
                    f"API error: {response.status_code}",
                    request=response.request,
                    response=response
                )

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

        # Filter out Kimi built-in tool calls (handled server-side)
        custom_tool_calls = [
            tc for tc in tool_calls_data
            if tc.get("id") and not is_builtin_tool_call(tc["function"]["name"])
        ]

        if custom_tool_calls:
            assistant_msg = {
                "role": "assistant",
                "content": full_response,
                "tool_calls": custom_tool_calls
            }
            self.conversation_history.append(assistant_msg)
            await self._save_message_to_db(assistant_msg)

            messages = [
                {"role": "system", "content": self._get_system_prompt()},
                *self.conversation_history
            ]

            async for token in self._handle_tool_calls(
                client, url, headers, custom_tool_calls, messages
            ):
                yield token
        else:
            if full_response:
                assistant_msg = {"role": "assistant", "content": full_response}
                self.conversation_history.append(assistant_msg)
                await self._save_message_to_db(assistant_msg)

    async def _handle_tool_calls(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: Dict[str, str],
        tool_calls: List[Dict],
        messages: List[Dict],
    ) -> AsyncGenerator[str, None]:
        """Execute tool calls and get final response."""
        for tool_call in tool_calls:
            tool_name = tool_call["function"]["name"]
            tool_id = tool_call.get("id", "")

            # Skip Kimi built-in tools ($web_search, $rethink, etc.)
            # — they are handled server-side by the Moonshot API.
            if is_builtin_tool_call(tool_name):
                logger.info(f"Skipping built-in tool: {tool_name} (handled by API)")
                continue

            try:
                arguments = json.loads(tool_call["function"]["arguments"])
            except json.JSONDecodeError:
                arguments = {}

            logger.info(f"Executing tool: {tool_name} with args: {arguments}")
            yield f"\n\n*Executing {tool_name}...*\n\n"

            if tool_name in self.tool_handlers:
                result = await self.tool_handlers[tool_name](arguments)
            else:
                result = {"error": f"Unknown tool: {tool_name}"}

            tool_msg = {
                "role": "tool",
                "tool_call_id": tool_id,
                "name": tool_name,
                "content": json.dumps(result)
            }
            messages.append(tool_msg)
            self.conversation_history.append(tool_msg)
            await self._save_message_to_db(tool_msg)

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": settings.kimi_chat_temperature,
            "top_p": 0.95,
            "thinking": {"type": "disabled"},
            "max_tokens": 4096,
        }

        async with client.stream("POST", url, json=payload, headers=headers) as response:
            response.raise_for_status()
            full_response = ""

            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue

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

            if full_response:
                assistant_msg = {"role": "assistant", "content": full_response}
                self.conversation_history.append(assistant_msg)
                await self._save_message_to_db(assistant_msg)

    async def _handle_update_section(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle the update_bp_section tool call."""
        logger.info(f"_handle_update_section called with args: {args}")
        logger.info(f"Context: entrepreneur_id={self.context.entrepreneur_id if self.context else None}, bp_id={self.context.business_plan_id if self.context else None}")

        if not self.context:
            logger.warning("No context available!")
            return {"error": "No business plan context available."}

        section_name = args.get("section_name")
        content = args.get("content")

        if not section_name or not content:
            logger.warning(f"Missing section_name or content: section_name={section_name}, content_len={len(content) if content else 0}")
            return {"error": "Missing section_name or content"}

        # Store in context
        self.context.generated_content[section_name] = content

        # Save to Neo4j if we have entrepreneur/bp IDs
        if self.context.entrepreneur_id and self.context.business_plan_id:
            logger.info(f"Saving to Neo4j: bp_id={self.context.business_plan_id}, section={section_name}")
            try:
                from app.agents.neo4j_agent import neo4j_agent
                result = await neo4j_agent.update_bp_section(
                    bp_id=self.context.business_plan_id,
                    section_slug=section_name,
                    content=content,
                    agent_name="kimi_service",
                )
                logger.info(f"Neo4j save result: success={result.success}")
            except Exception as e:
                logger.error(f"Failed to save to Neo4j: {e}", exc_info=True)
        else:
            logger.warning(f"Not saving to Neo4j: entrepreneur_id={self.context.entrepreneur_id}, bp_id={self.context.business_plan_id}")

        return {
            "success": True,
            "section": section_name,
            "message": f"Updated {section_name} section"
        }

    async def _handle_get_status(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Handle the get_bp_status tool call."""
        if not self.context:
            return {"status": "no_context", "message": "No business plan is being worked on."}

        return {
            "entrepreneur_id": self.context.entrepreneur_id,
            "business_plan_id": self.context.business_plan_id,
            "company_name": self.context.company_name,
            "industry": self.context.industry,
            "completed_sections": list(self.context.generated_content.keys()),
            "status": "in_progress" if self.context.generated_content else "new"
        }


def create_kimi_service() -> KimiService:
    """Factory function to create a new KimiService instance."""
    return KimiService()


# Singleton for backwards compatibility
kimi_service = KimiService()
