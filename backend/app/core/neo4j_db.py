"""
Neo4j database connection and graph operations module.

This is the primary data store for BP Agent Studio.
All entrepreneur and business plan data is stored in Neo4j.
"""

from typing import Optional, Dict, Any, List
from contextlib import asynccontextmanager
import logging

from app.core.config import settings

logger = logging.getLogger(__name__)

# Neo4j is required for this project
try:
    from neo4j import AsyncGraphDatabase, AsyncDriver
    NEO4J_AVAILABLE = True
except ImportError:
    NEO4J_AVAILABLE = False
    AsyncGraphDatabase = None
    AsyncDriver = None
    logger.error("Neo4j driver not installed. Please install: pip install neo4j")


class Neo4jConnection:
    """Manages Neo4j database connection and provides base operations."""

    _driver: Optional[AsyncDriver] = None
    _instance: Optional["Neo4jConnection"] = None

    def __new__(cls) -> "Neo4jConnection":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def connect(self) -> None:
        """Initialize the Neo4j driver connection."""
        if not NEO4J_AVAILABLE:
            logger.error("Neo4j driver not installed")
            return

        if self._driver is None:
            try:
                self._driver = AsyncGraphDatabase.driver(
                    settings.neo4j_uri,
                    auth=(settings.neo4j_user, settings.neo4j_password),
                )
                await self._driver.verify_connectivity()
                logger.info("Connected to Neo4j database")
            except Exception as e:
                logger.error(f"Failed to connect to Neo4j: {e}")
                self._driver = None

    async def close(self) -> None:
        """Close the Neo4j driver connection."""
        if self._driver is not None:
            await self._driver.close()
            self._driver = None
            logger.info("Disconnected from Neo4j database")

    @property
    def driver(self) -> Optional[AsyncDriver]:
        """Get the Neo4j driver instance."""
        return self._driver

    def is_connected(self) -> bool:
        """Check if Neo4j is connected."""
        return self._driver is not None

    @asynccontextmanager
    async def session(self):
        """Get a Neo4j session as async context manager."""
        if self._driver is None:
            raise RuntimeError("Neo4j driver not initialized. Call connect() first.")
        async with self._driver.session(database=settings.neo4j_database) as session:
            yield session

    async def execute_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        database: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Execute a Cypher query and return results."""
        if self._driver is None:
            raise RuntimeError("Neo4j driver not initialized")

        # Try configured database, fallback to default "neo4j" on Community edition
        db = database or settings.neo4j_database
        try:
            async with self._driver.session(database=db) as session:
                result = await session.run(query, parameters or {})
                records = await result.data()
                return records
        except Exception as e:
            if "database does not exist" in str(e).lower():
                # Fallback to default database
                async with self._driver.session(database="neo4j") as session:
                    result = await session.run(query, parameters or {})
                    records = await result.data()
                    return records
            raise

    async def init_schema(self) -> None:
        """Initialize the graph schema with constraints and indexes."""
        if self._driver is None:
            logger.warning("Neo4j not connected, skipping schema initialization")
            return

        # Try to create database if using Enterprise edition (will fail silently on Community)
        try:
            async with self._driver.session(database="system") as session:
                await session.run(f"CREATE DATABASE {settings.neo4j_database} IF NOT EXISTS")
                logger.info(f"Database '{settings.neo4j_database}' ensured")
        except Exception as e:
            # Community edition - use default neo4j database with platform isolation
            logger.debug(f"Using default database with platform isolation: {e}")

        schema_queries = [
            # Entrepreneur constraints - use composite for platform isolation
            """
            CREATE INDEX entrepreneur_platform IF NOT EXISTS
            FOR (e:Entrepreneur) ON (e.platform, e.id)
            """,
            # BusinessPlan constraints
            """
            CREATE INDEX bp_platform IF NOT EXISTS
            FOR (bp:BusinessPlan) ON (bp.platform, bp.id)
            """,
            # Tab constraints
            """
            CREATE INDEX tab_slug IF NOT EXISTS
            FOR (t:Tab) ON (t.slug)
            """,
            # Card constraints
            """
            CREATE INDEX card_id IF NOT EXISTS
            FOR (c:Card) ON (c.id)
            """,
            # Conversation constraints - for chat history persistence
            """
            CREATE INDEX conversation_platform IF NOT EXISTS
            FOR (c:Conversation) ON (c.platform, c.id)
            """,
            """
            CREATE INDEX conversation_entrepreneur IF NOT EXISTS
            FOR (c:Conversation) ON (c.entrepreneur_id)
            """,
            # Message constraints
            """
            CREATE INDEX message_conversation IF NOT EXISTS
            FOR (m:Message) ON (m.conversation_id)
            """,
            # Data Room — DataRoom node (one per BP)
            """
            CREATE INDEX dataroom_bp IF NOT EXISTS
            FOR (d:DataRoom) ON (d.business_plan_id)
            """,
            # Data Room — Folder node (path-based lookup)
            """
            CREATE INDEX folder_bp_path IF NOT EXISTS
            FOR (f:Folder) ON (f.business_plan_id, f.path)
            """,
            """
            CREATE INDEX folder_id IF NOT EXISTS
            FOR (f:Folder) ON (f.id)
            """,
            # Data Room — File node
            """
            CREATE INDEX file_bp_path IF NOT EXISTS
            FOR (f:File) ON (f.business_plan_id, f.path)
            """,
            """
            CREATE INDEX file_id IF NOT EXISTS
            FOR (f:File) ON (f.id)
            """,
            # Card version history
            """
            CREATE INDEX cardversion_id IF NOT EXISTS
            FOR (v:CardVersion) ON (v.id)
            """,
            # Uniqueness constraints — prevent duplicate IDs across the platform
            """
            CREATE CONSTRAINT entrepreneur_id_unique IF NOT EXISTS
            FOR (e:Entrepreneur) REQUIRE e.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT bp_id_unique IF NOT EXISTS
            FOR (bp:BusinessPlan) REQUIRE bp.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT conversation_id_unique IF NOT EXISTS
            FOR (c:Conversation) REQUIRE c.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT message_id_unique IF NOT EXISTS
            FOR (m:Message) REQUIRE m.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT card_id_unique IF NOT EXISTS
            FOR (c:Card) REQUIRE c.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT folder_id_unique IF NOT EXISTS
            FOR (f:Folder) REQUIRE f.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT file_id_unique IF NOT EXISTS
            FOR (f:File) REQUIRE f.id IS UNIQUE
            """,
            # ── Investor module (P1+) ──────────────────────────────────
            # Investor identity — sibling to :Entrepreneur
            """
            CREATE INDEX investor_platform IF NOT EXISTS
            FOR (i:Investor) ON (i.platform, i.id)
            """,
            """
            CREATE CONSTRAINT investor_id_unique IF NOT EXISTS
            FOR (i:Investor) REQUIRE i.id IS UNIQUE
            """,
            # BP visibility tier — speed up the common visible_bps_for query
            """
            CREATE INDEX bp_visibility IF NOT EXISTS
            FOR (bp:BusinessPlan) ON (bp.platform, bp.visibility)
            """,
            # CAN_VIEW relationship status — investor↔entrepreneur access edges
            """
            CREATE INDEX can_view_status IF NOT EXISTS
            FOR ()-[r:CAN_VIEW]-() ON (r.status)
            """,
            # ── Auth (real users — restructure plan) ──────────────────
            """
            CREATE CONSTRAINT user_id_unique IF NOT EXISTS
            FOR (u:User) REQUIRE u.id IS UNIQUE
            """,
            """
            CREATE CONSTRAINT user_email_unique IF NOT EXISTS
            FOR (u:User) REQUIRE u.email IS UNIQUE
            """,
            """
            CREATE INDEX user_role IF NOT EXISTS
            FOR (u:User) ON (u.role)
            """,
            # ── Tagging system (P5) ────────────────────────────────────
            # Tag uniqueness within a (platform, namespace, value) triple
            """
            CREATE CONSTRAINT tag_natural_key IF NOT EXISTS
            FOR (t:Tag) REQUIRE (t.platform, t.namespace, t.value) IS UNIQUE
            """,
            # Lookup by namespace+value
            """
            CREATE INDEX tag_namespace_value IF NOT EXISTS
            FOR (t:Tag) ON (t.platform, t.namespace, t.value)
            """,
            # ── Tag governance (P6) ────────────────────────────────────
            # Tag.status filter (pending / approved / merged) for the
            # admin-agent queue and RAG path which only matches approved.
            """
            CREATE INDEX tag_status IF NOT EXISTS
            FOR (t:Tag) ON (t.status)
            """,
            # TagDecision audit log — every admin-agent action.
            """
            CREATE CONSTRAINT tag_decision_id_unique IF NOT EXISTS
            FOR (d:TagDecision) REQUIRE d.id IS UNIQUE
            """,
            # ── Backfill: existing :Tag nodes get status='approved' +
            # assign an id (closed-vocab era didn't have ids). Idempotent.
            """
            MATCH (t:Tag) WHERE t.status IS NULL OR t.id IS NULL
            SET t.id = COALESCE(t.id, randomUUID()),
                t.status = COALESCE(t.status, 'approved'),
                t.definition = COALESCE(t.definition, t.value),
                t.created_at = COALESCE(t.created_at, datetime()),
                t.approved_at = COALESCE(t.approved_at, datetime())
            """,
            # ── Seed master vocabulary from the closed-vocab list so RAG
            # queries against well-known tags (fintech, mena, …) resolve
            # even before any BP has been auto-tagged with them.
            # Idempotent — MERGE on the natural key, only fills missing fields.
            """
            UNWIND [
              {ns: 'stage', v: 'pre_revenue'},
              {ns: 'stage', v: 'mvp'},
              {ns: 'stage', v: 'early_revenue'},
              {ns: 'stage', v: 'growth'},
              {ns: 'stage', v: 'scaling'},
              {ns: 'stage', v: 'mature'},
              {ns: 'sector', v: 'saas'},
              {ns: 'sector', v: 'marketplace'},
              {ns: 'sector', v: 'fintech'},
              {ns: 'sector', v: 'healthtech'},
              {ns: 'sector', v: 'climatetech'},
              {ns: 'sector', v: 'ecommerce'},
              {ns: 'sector', v: 'realestate'},
              {ns: 'sector', v: 'prop_trading'},
              {ns: 'sector', v: 'edtech'},
              {ns: 'sector', v: 'logistics'},
              {ns: 'sector', v: 'agritech'},
              {ns: 'sector', v: 'deeptech'},
              {ns: 'sector', v: 'consumer'},
              {ns: 'sector', v: 'media'},
              {ns: 'sector', v: 'other'},
              {ns: 'business_model', v: 'subscription'},
              {ns: 'business_model', v: 'transaction_fee'},
              {ns: 'business_model', v: 'marketplace'},
              {ns: 'business_model', v: 'licensing'},
              {ns: 'business_model', v: 'ads'},
              {ns: 'business_model', v: 'service'},
              {ns: 'business_model', v: 'product'},
              {ns: 'business_model', v: 'freemium'},
              {ns: 'business_model', v: 'usage_based'},
              {ns: 'region', v: 'mena'},
              {ns: 'region', v: 'eu'},
              {ns: 'region', v: 'us'},
              {ns: 'region', v: 'uk'},
              {ns: 'region', v: 'sea'},
              {ns: 'region', v: 'latam'},
              {ns: 'region', v: 'africa'},
              {ns: 'region', v: 'global'},
              {ns: 'raise_size', v: 'pre_seed'},
              {ns: 'raise_size', v: 'seed'},
              {ns: 'raise_size', v: 'series_a'},
              {ns: 'raise_size', v: 'series_b'},
              {ns: 'raise_size', v: 'series_c_plus'},
              {ns: 'raise_size', v: 'growth_round'},
              {ns: 'raise_size', v: 'bootstrapped'},
              {ns: 'customer', v: 'b2b_smb'},
              {ns: 'customer', v: 'b2b_mid_market'},
              {ns: 'customer', v: 'b2b_enterprise'},
              {ns: 'customer', v: 'b2c'},
              {ns: 'customer', v: 'd2c'},
              {ns: 'customer', v: 'b2g'},
              {ns: 'customer', v: 'b2b2c'}
            ] AS row
            MERGE (t:Tag {platform: 'bp_agent_studio', namespace: row.ns, value: row.v})
              ON CREATE SET t.id = randomUUID(),
                            t.status = 'approved',
                            t.definition = row.v,
                            t.created_at = datetime(),
                            t.approved_at = datetime()
              ON MATCH SET t.id = COALESCE(t.id, randomUUID()),
                           t.status = COALESCE(t.status, 'approved')
            """,
        ]

        # Use the configured database (falls back to neo4j on Community)
        db_name = settings.neo4j_database
        try:
            async with self._driver.session(database=db_name) as session:
                for query in schema_queries:
                    try:
                        await session.run(query)
                    except Exception as e:
                        logger.debug(f"Schema query result: {e}")
            logger.info(f"Neo4j schema initialized in database '{db_name}'")
        except Exception:
            # Fallback to default database
            async with self._driver.session(database="neo4j") as session:
                for query in schema_queries:
                    try:
                        await session.run(query)
                    except Exception as e:
                        logger.debug(f"Schema query result: {e}")
            logger.info("Neo4j schema initialized in default database with platform isolation")


# Singleton instance
neo4j_conn = Neo4jConnection()


async def get_neo4j() -> Neo4jConnection:
    """Dependency injection for Neo4j connection."""
    return neo4j_conn


async def init_neo4j() -> None:
    """Initialize Neo4j connection and schema (called at app startup)."""
    await neo4j_conn.connect()
    if neo4j_conn.is_connected():
        await neo4j_conn.init_schema()


async def close_neo4j() -> None:
    """Close Neo4j connection (called at app shutdown)."""
    await neo4j_conn.close()
