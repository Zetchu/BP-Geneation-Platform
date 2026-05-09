"""
Auth Service — :User node CRUD, password hashing, JWT issue/verify.

Schema:
    (:User {id, email, password_hash, role, created_at, updated_at})
    role ∈ {entrepreneur, investor, admin}

Roles entrepreneur and investor have exactly one profile attached:
    (:User)-[:HAS_PROFILE]->(:Entrepreneur | :Investor)

Admin users have no profile node.

JWT shape (claims):
    sub: user_id
    email: user.email
    role: user.role
    exp: int (Unix seconds)
    iat: int (Unix seconds)
"""

from __future__ import annotations

import logging
import time
import uuid
import bcrypt
from typing import Any, Dict, Optional

from jose import jwt, JWTError

from app.core.config import settings
from app.core.neo4j_db import neo4j_conn

logger = logging.getLogger(__name__)


VALID_ROLES = {"entrepreneur", "investor", "admin"}


def hash_password(plain: str) -> str:
    # bcrypt requires bytes, so encode the plain text string
    pwd_bytes = plain.encode('utf-8')
    # Generate the salt and hash the password
    salt = bcrypt.gensalt()
    hashed_bytes = bcrypt.hashpw(password=pwd_bytes, salt=salt)
    # The database stores the hash as a string, so decode the resulting bytes
    return hashed_bytes.decode('utf-8')


def verify_password(plain: str, hashed: str) -> bool:
    try:
        # Both the plaintext password and the stored hash need to be bytes
        plain_bytes = plain.encode('utf-8')
        hashed_bytes = hashed.encode('utf-8')
        return bcrypt.checkpw(password=plain_bytes, hashed_password=hashed_bytes)
    except Exception:
        return False


def issue_jwt(user_id: str, email: str, role: str) -> str:
    now = int(time.time())
    claims = {
        "sub": user_id,
        "email": email,
        "role": role,
        "iat": now,
        "exp": now + settings.jwt_expiry_seconds,
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_jwt(token: str) -> Optional[Dict[str, Any]]:
    """Returns the claims dict or None on any failure (expired, malformed,
    bad signature). Caller treats None as 'no identity'."""
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError as e:
        logger.debug(f"JWT decode failed: {e}")
        return None


# ─── User CRUD ──────────────────────────────────────────────────────────


class AuthService:
    def is_available(self) -> bool:
        return neo4j_conn.is_connected()

    async def create_user(
        self,
        email: str,
        password: str,
        role: str,
        profile_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Create a :User and optionally link to an existing profile.

        `profile_id` is the id of the existing :Entrepreneur or :Investor
        node to link via [:HAS_PROFILE]. Caller is responsible for ensuring
        the profile exists and matches the role.
        """
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'")
        if not email or "@" not in email:
            raise ValueError("Email must be a valid address")
        if not password or len(password) < 6:
            raise ValueError("Password must be at least 6 characters")

        # Check for existing email
        existing = await self.get_user_by_email(email)
        if existing:
            raise ValueError("Email already registered")

        user_id = str(uuid.uuid4())
        params = {
            "id": user_id,
            "email": email.strip().lower(),
            "password_hash": hash_password(password),
            "role": role,
        }

        if role == "admin" or profile_id is None:
            query = """
            CREATE (u:User {
                id: $id, email: $email, password_hash: $password_hash,
                role: $role, created_at: datetime(), updated_at: datetime()
            })
            RETURN u.id AS id, u.email AS email, u.role AS role,
                   toString(u.created_at) AS created_at
            """
        else:
            params["profile_id"] = profile_id
            profile_label = "Entrepreneur" if role == "entrepreneur" else "Investor"
            query = f"""
            MATCH (p:{profile_label} {{id: $profile_id}})
            CREATE (u:User {{
                id: $id, email: $email, password_hash: $password_hash,
                role: $role, created_at: datetime(), updated_at: datetime()
            }})
            CREATE (u)-[:HAS_PROFILE]->(p)
            RETURN u.id AS id, u.email AS email, u.role AS role,
                   toString(u.created_at) AS created_at
            """
        rows = await neo4j_conn.execute_query(query, params)
        return rows[0] if rows else None

    async def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected() or not email:
            return None
        query = """
        MATCH (u:User {email: $email})
        OPTIONAL MATCH (u)-[:HAS_PROFILE]->(p)
        RETURN u.id AS id, u.email AS email, u.password_hash AS password_hash,
               u.role AS role, toString(u.created_at) AS created_at,
               head(labels(p)) AS profile_label, p.id AS profile_id
        """
        rows = await neo4j_conn.execute_query(
            query, {"email": email.strip().lower()}
        )
        return rows[0] if rows else None

    async def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if not neo4j_conn.is_connected() or not user_id:
            return None
        query = """
        MATCH (u:User {id: $id})
        OPTIONAL MATCH (u)-[:HAS_PROFILE]->(p)
        RETURN u.id AS id, u.email AS email, u.role AS role,
               toString(u.created_at) AS created_at,
               head(labels(p)) AS profile_label, p.id AS profile_id
        """
        rows = await neo4j_conn.execute_query(query, {"id": user_id})
        return rows[0] if rows else None

    async def authenticate(
        self, email: str, password: str
    ) -> Optional[Dict[str, Any]]:
        """Returns the user dict on success, None on any failure
        (wrong email, wrong password, missing user)."""
        user = await self.get_user_by_email(email)
        if not user:
            return None
        if not verify_password(password, user.get("password_hash") or ""):
            return None
        # Strip the password hash before returning
        user = {k: v for k, v in user.items() if k != "password_hash"}
        return user

    async def change_password(
        self, user_id: str, old_password: str, new_password: str
    ) -> bool:
        if not new_password or len(new_password) < 6:
            raise ValueError("New password must be at least 6 characters")
        # Re-fetch with hash
        rows = await neo4j_conn.execute_query(
            "MATCH (u:User {id: $id}) RETURN u.password_hash AS h", {"id": user_id}
        )
        if not rows:
            return False
        if not verify_password(old_password, rows[0]["h"] or ""):
            return False
        await neo4j_conn.execute_query(
            """
            MATCH (u:User {id: $id})
            SET u.password_hash = $new_hash, u.updated_at = datetime()
            """,
            {"id": user_id, "new_hash": hash_password(new_password)},
        )
        return True

    async def attach_profile(
        self, user_id: str, profile_label: str, profile_id: str
    ) -> bool:
        """Attach a :Entrepreneur or :Investor profile to a user (used by
        the migration claim flow). Idempotent."""
        if profile_label not in ("Entrepreneur", "Investor"):
            raise ValueError(f"Invalid profile label '{profile_label}'")
        query = f"""
        MATCH (u:User {{id: $user_id}})
        MATCH (p:{profile_label} {{id: $profile_id}})
        MERGE (u)-[:HAS_PROFILE]->(p)
        RETURN p.id AS id
        """
        rows = await neo4j_conn.execute_query(
            query, {"user_id": user_id, "profile_id": profile_id}
        )
        return bool(rows)


_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service
