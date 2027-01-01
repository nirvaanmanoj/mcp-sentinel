"""What each role may do in the management API.

This governs the dashboard only. Which *tools* a role may call is decided by the policy
engine, so that it can be configured without a code change.
"""

from enum import StrEnum

from sentinel.db.models import Role


class Permission(StrEnum):
    MANAGE_USERS = "users:manage"
    MANAGE_OWN_API_KEYS = "api_keys:manage_own"
    MANAGE_ALL_API_KEYS = "api_keys:manage_all"
    MANAGE_POLICIES = "policies:manage"
    DECIDE_APPROVALS = "approvals:decide"
    VIEW_ALL_AUDIT = "audit:view_all"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.DEVELOPER: frozenset({Permission.MANAGE_OWN_API_KEYS}),
    Role.VIEWER: frozenset(),
}


def has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
