"""
Elexa Digital — Authentication & RBAC
=======================================
JWT-based auth with role-based access control.
Roles: admin, manager, kds_staff, cashier, customer
"""

import hashlib
import jwt
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Optional, Dict, List

from config import settings
from database import fetch_one, execute


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def verify_password(password: str, hashed: str) -> bool:
    return hash_password(password) == hashed


def create_token(user_id: int, username: str, role: str) -> str:
    payload = {
        "user_id": user_id,
        "username": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=settings.JWT_EXPIRY_HOURS),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> Optional[Dict]:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def authenticate_user(username: str, password: str) -> Optional[Dict]:
    user = fetch_one(
        "SELECT * FROM users WHERE username = ? AND is_active = 1",
        (username,),
    )
    if not user:
        return None
    if not verify_password(password, user["password_hash"]):
        return None

    execute(
        "UPDATE users SET last_login = datetime('now') WHERE id = ?",
        (user["id"],),
    )
    return {
        "id": user["id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "token": create_token(user["id"], user["username"], user["role"]),
    }


# ── Role Permission Matrix ───────────────────────────────────

ROLE_PERMISSIONS = {
    "admin": [
        "view_dashboard", "manage_menu", "manage_users", "manage_orders",
        "view_analytics", "manage_kds", "process_payments", "view_reports",
        "manage_settings", "export_data",
    ],
    "manager": [
        "view_dashboard", "manage_menu", "manage_orders", "view_analytics",
        "manage_kds", "process_payments", "view_reports",
    ],
    "kds_staff": [
        "view_kds", "update_order_status",
    ],
    "cashier": [
        "view_orders", "create_orders", "process_payments",
    ],
    "customer": [
        "view_menu", "place_order", "view_own_orders",
    ],
}


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, [])


def require_role(*allowed_roles):
    """Decorator-style check (used manually in route handlers)."""
    def check(user_role: str) -> bool:
        return user_role in allowed_roles
    return check
