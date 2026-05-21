"""
Conversation Service - Neo4j operations for chat conversation persistence.

This service handles:
- Conversation creation and retrieval
- Message storage and history
- Conversation listing per entrepreneur
"""

from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
import uuid
import logging

from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)

# Platform identifier for data isolation
PLATFORM = "bp_agent_studio"


class ConversationService:
    """Service for managing chat conversations in Neo4j."""

    def is_available(self) -> bool:
        """Check if Neo4j is connected."""
        return neo4j_conn.is_connected()

    # -------------------------------------------------------------------------
    # Conversation Operations
    # -------------------------------------------------------------------------

    async def create_conversation(
        self,
        entrepreneur_id: str,
        title: Optional[str] = None,
        business_plan_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Create a new conversation for an entrepreneur, scoped to a BP if provided."""
        if not neo4j_conn.is_connected():
            return None

        conversation_id = str(uuid.uuid4())
        now = datetime.utcnow().isoformat()

        # Generate default title if not provided
        if not title:
            title = f"Conversation {now[:10]}"

        if business_plan_id:
            query = """
            MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
            MATCH (bp:BusinessPlan {id: $business_plan_id, platform: $platform})
            CREATE (c:Conversation {
                id: $id,
                platform: $platform,
                entrepreneur_id: $entrepreneur_id,
                business_plan_id: $business_plan_id,
                title: $title,
                message_count: 0,
                created_at: $now,
                updated_at: $now
            })
            CREATE (e)-[:HAS_CONVERSATION]->(c)
            CREATE (bp)-[:HAS_CONVERSATION]->(c)
            RETURN c.id AS id,
                   c.title AS title,
                   c.business_plan_id AS business_plan_id,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at
            """
            params = {
                "id": conversation_id,
                "entrepreneur_id": entrepreneur_id,
                "business_plan_id": business_plan_id,
                "title": title,
                "platform": PLATFORM,
                "now": now,
            }
        else:
            query = """
            MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
            CREATE (c:Conversation {
                id: $id,
                platform: $platform,
                entrepreneur_id: $entrepreneur_id,
                title: $title,
                message_count: 0,
                created_at: $now,
                updated_at: $now
            })
            CREATE (e)-[:HAS_CONVERSATION]->(c)
            RETURN c.id AS id,
                   c.title AS title,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at
            """
            params = {
                "id": conversation_id,
                "entrepreneur_id": entrepreneur_id,
                "title": title,
                "platform": PLATFORM,
                "now": now,
            }

        result = await neo4j_conn.execute_query(query, params)
        if result:
            logger.info(f"Created conversation {conversation_id} for entrepreneur {entrepreneur_id}, bp={business_plan_id}")
            return result[0]
        return None

    async def get_conversation(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        """Get a conversation by ID with its messages."""
        if not neo4j_conn.is_connected():
            return None

        query = """
        MATCH (c:Conversation {id: $id, platform: $platform})
        OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
        WITH c, m
        ORDER BY m.order_index ASC
        RETURN c.id AS id,
               c.title AS title,
               c.entrepreneur_id AS entrepreneur_id,
               c.business_plan_id AS business_plan_id,
               c.message_count AS message_count,
               c.created_at AS created_at,
               c.updated_at AS updated_at,
               COLLECT(CASE WHEN m IS NOT NULL THEN {
                   id: m.id,
                   role: m.role,
                   content: m.content,
                   tool_name: m.tool_name,
                   tool_call_id: m.tool_call_id,
                   tool_calls: m.tool_calls,
                   order_index: m.order_index,
                   created_at: m.created_at
               } END) AS messages
        """

        result = await neo4j_conn.execute_query(query, {
            "id": conversation_id,
            "platform": PLATFORM,
        })

        if result:
            data = result[0]
            # Filter out null messages
            data["messages"] = [m for m in data["messages"] if m is not None]
            return data
        return None

    async def get_entrepreneur_conversations(
        self,
        entrepreneur_id: str,
        limit: int = 50,
        business_plan_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Get conversations for an entrepreneur, optionally scoped to a BP.

        When business_plan_id is provided, only returns conversations linked to
        that BP (via HAS_CONVERSATION from BusinessPlan). Otherwise returns all
        conversations for the entrepreneur.
        """
        if not neo4j_conn.is_connected():
            return []

        if business_plan_id:
            query = """
            MATCH (bp:BusinessPlan {id: $business_plan_id, platform: $platform})
                   -[:HAS_CONVERSATION]->(c:Conversation)
            WHERE c.entrepreneur_id = $entrepreneur_id OR EXISTS {
                MATCH (e:Entrepreneur {id: $entrepreneur_id})-[:HAS_CONVERSATION]->(c)
            }
            OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
            WITH c, m
            ORDER BY m.order_index DESC
            WITH c, COLLECT(m)[0] AS last_message
            RETURN c.id AS id,
                   c.title AS title,
                   c.business_plan_id AS business_plan_id,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at,
                   CASE WHEN last_message IS NOT NULL
                        THEN last_message.content
                        ELSE null
                   END AS last_message_preview
            ORDER BY c.updated_at DESC
            LIMIT $limit
            """
            params = {
                "entrepreneur_id": entrepreneur_id,
                "business_plan_id": business_plan_id,
                "platform": PLATFORM,
                "limit": limit,
            }
        else:
            query = """
            MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
                   -[:HAS_CONVERSATION]->(c:Conversation)
            OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
            WITH c, m
            ORDER BY m.order_index DESC
            WITH c, COLLECT(m)[0] AS last_message
            RETURN c.id AS id,
                   c.title AS title,
                   c.business_plan_id AS business_plan_id,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at,
                   CASE WHEN last_message IS NOT NULL
                        THEN last_message.content
                        ELSE null
                   END AS last_message_preview
            ORDER BY c.updated_at DESC
            LIMIT $limit
            """
            params = {
                "entrepreneur_id": entrepreneur_id,
                "platform": PLATFORM,
                "limit": limit,
            }

        result = await neo4j_conn.execute_query(query, params)

        # Truncate last_message_preview to 100 chars
        for conv in result:
            if conv.get("last_message_preview"):
                preview = conv["last_message_preview"]
                if len(preview) > 100:
                    conv["last_message_preview"] = preview[:100] + "..."

        return result

    async def get_latest_conversation(
        self,
        entrepreneur_id: str,
        business_plan_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Get the most recent conversation for an entrepreneur, optionally scoped to BP."""
        if not neo4j_conn.is_connected():
            return None

        if business_plan_id:
            query = """
            MATCH (bp:BusinessPlan {id: $business_plan_id, platform: $platform})
                   -[:HAS_CONVERSATION]->(c:Conversation)
            RETURN c.id AS id,
                   c.title AS title,
                   c.business_plan_id AS business_plan_id,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at
            ORDER BY c.updated_at DESC
            LIMIT 1
            """
            params = {"business_plan_id": business_plan_id, "platform": PLATFORM}
        else:
            query = """
            MATCH (e:Entrepreneur {id: $entrepreneur_id, platform: $platform})
                   -[:HAS_CONVERSATION]->(c:Conversation)
            RETURN c.id AS id,
                   c.title AS title,
                   c.message_count AS message_count,
                   c.created_at AS created_at,
                   c.updated_at AS updated_at
            ORDER BY c.updated_at DESC
            LIMIT 1
            """
            params = {"entrepreneur_id": entrepreneur_id, "platform": PLATFORM}

        result = await neo4j_conn.execute_query(query, params)
        return result[0] if result else None

    async def update_conversation_title(
        self,
        conversation_id: str,
        title: str,
    ) -> bool:
        """Update the title of a conversation."""
        if not neo4j_conn.is_connected():
            return False

        query = """
        MATCH (c:Conversation {id: $id, platform: $platform})
        SET c.title = $title,
            c.updated_at = $now
        RETURN c.id
        """

        result = await neo4j_conn.execute_query(query, {
            "id": conversation_id,
            "title": title,
            "platform": PLATFORM,
            "now": datetime.utcnow().isoformat(),
        })

        return len(result) > 0

    async def delete_conversation(self, conversation_id: str) -> bool:
        """Delete a conversation and all its messages."""
        if not neo4j_conn.is_connected():
            return False

        query = """
        MATCH (c:Conversation {id: $id, platform: $platform})
        OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
        DETACH DELETE c, m
        RETURN count(*) AS deleted
        """

        result = await neo4j_conn.execute_query(query, {
            "id": conversation_id,
            "platform": PLATFORM,
        })

        if result and result[0].get("deleted", 0) > 0:
            logger.info(f"Deleted conversation {conversation_id}")
            return True
        return False

    # -------------------------------------------------------------------------
    # Message Operations
    # -------------------------------------------------------------------------

    async def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        tool_name: Optional[str] = None,
        tool_call_id: Optional[str] = None,
        tool_calls: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Add a message to a conversation."""
        if not neo4j_conn.is_connected():
            return None

        message_id = str(uuid.uuid4())
        now = datetime.utcnow().isoformat()

        query = """
        MATCH (c:Conversation {id: $conversation_id, platform: $platform})
        CREATE (m:Message {
            id: $id,
            conversation_id: $conversation_id,
            role: $role,
            content: $content,
            tool_name: $tool_name,
            tool_call_id: $tool_call_id,
            tool_calls: $tool_calls,
            order_index: c.message_count,
            created_at: $now
        })
        CREATE (c)-[:HAS_MESSAGE]->(m)
        SET c.message_count = c.message_count + 1,
            c.updated_at = $now
        RETURN m.id AS id,
               m.role AS role,
               m.content AS content,
               m.order_index AS order_index,
               m.created_at AS created_at
        """

        result = await neo4j_conn.execute_query(query, {
            "id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "tool_name": tool_name,
            "tool_call_id": tool_call_id,
            "tool_calls": tool_calls,
            "platform": PLATFORM,
            "now": now,
        })

        if result:
            return result[0]
        return None

    async def get_conversation_messages(
        self,
        conversation_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Get messages for a conversation."""
        if not neo4j_conn.is_connected():
            return []

        query = """
        MATCH (c:Conversation {id: $conversation_id, platform: $platform})
               -[:HAS_MESSAGE]->(m:Message)
        RETURN m.id AS id,
               m.role AS role,
               m.content AS content,
               m.tool_name AS tool_name,
               m.tool_call_id AS tool_call_id,
               m.tool_calls AS tool_calls,
               m.order_index AS order_index,
               m.created_at AS created_at
        ORDER BY m.order_index ASC
        SKIP $offset
        LIMIT $limit
        """

        return await neo4j_conn.execute_query(query, {
            "conversation_id": conversation_id,
            "platform": PLATFORM,
            "limit": limit,
            "offset": offset,
        })

    async def get_messages_for_api(
        self,
        conversation_id: str,
    ) -> List[Dict[str, str]]:
        """
        Get messages formatted for the LLM API (role + content only).
        This is used to restore conversation history for the AI.
        """
        if not neo4j_conn.is_connected():
            return []

        messages = await self.get_conversation_messages(conversation_id)

        api_messages = []
        for msg in messages:
            api_msg = {
                "role": msg["role"],
                "content": msg["content"] or "",
            }
            # Add tool-specific fields if present
            if msg.get("tool_calls"):
                api_msg["tool_calls"] = msg["tool_calls"]
            if msg.get("tool_call_id"):
                api_msg["tool_call_id"] = msg["tool_call_id"]
            if msg.get("tool_name"):
                api_msg["name"] = msg["tool_name"]

            api_messages.append(api_msg)

        return api_messages

    # -------------------------------------------------------------------------
    # Cleanup Operations
    # -------------------------------------------------------------------------

    async def cleanup_old_conversations(self, days: int = 30) -> int:
        """Delete conversations older than specified days."""
        if not neo4j_conn.is_connected():
            return 0

        # Calculate cutoff date
        cutoff = datetime.utcnow() - timedelta(days=days)

        query = """
        MATCH (c:Conversation {platform: $platform})
        WHERE c.updated_at < $cutoff
        OPTIONAL MATCH (c)-[:HAS_MESSAGE]->(m:Message)
        WITH c, COLLECT(m) AS messages
        DETACH DELETE c
        FOREACH (m IN messages | DELETE m)
        RETURN count(c) AS deleted
        """

        result = await neo4j_conn.execute_query(query, {
            "platform": PLATFORM,
            "cutoff": cutoff.isoformat(),
        })

        deleted = result[0].get("deleted", 0) if result else 0
        if deleted > 0:
            logger.info(f"Cleaned up {deleted} old conversations")
        return deleted


# Singleton instance
conversation_service = ConversationService()
