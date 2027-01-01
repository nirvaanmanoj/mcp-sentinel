"""policies

Revision ID: 0002
Revises: 0001
Create Date: 2027-01-01 13:20:16.815242
"""

import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


EVERYONE = ["admin", "developer", "viewer"]
EDITORS = ["admin", "developer"]

# Starting policies for the sandbox. Inserted here so that it happens exactly once: if an
# administrator deletes one, no restart brings it back.
DEFAULT_POLICIES = [
    {
        "name": "Read shared files",
        "explanation": "Everyone may browse and read files outside the restricted area.",
        "effect": "allow",
        "roles": EVERYONE,
        "tools": ["list_files", "read_file"],
        "paths": ["/", "/public/**", "/projects/**", "/protected/**"],
    },
    {
        "name": "Write working files",
        "explanation": "Developers and administrators may create and edit working files.",
        "effect": "allow",
        "roles": EDITORS,
        "tools": ["write_file"],
        "paths": ["/public/**", "/projects/**"],
    },
    {
        "name": "Approve deletions",
        "explanation": "Deleting a file cannot be undone, so a person must confirm it.",
        "effect": "require_approval",
        "roles": EDITORS,
        "tools": ["delete_file"],
        "paths": ["/public/**", "/projects/**", "/protected/**"],
    },
    {
        "name": "Approve changes to protected files",
        "explanation": "Protected files are sensitive, so a person must confirm each change.",
        "effect": "require_approval",
        "roles": EDITORS,
        "tools": ["write_file"],
        "paths": ["/protected/**"],
    },
    {
        "name": "Block the restricted area",
        "explanation": "Agents may not touch the restricted area in any way.",
        "effect": "deny",
        "roles": EVERYONE,
        "tools": ["*"],
        "paths": ["/restricted/**"],
    },
    {
        "name": "Block writing private keys",
        "explanation": "Private keys must not be written to files.",
        "effect": "deny",
        "roles": EVERYONE,
        "tools": ["write_file"],
        "conditions": [
            {"argument": "content", "operator": "contains", "value": "PRIVATE KEY-----"}
        ],
    },
]


def upgrade() -> None:
    policies = op.create_table(
        "policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("explanation", sa.String(length=300), nullable=False),
        sa.Column("effect", sa.String(length=20), nullable=False),
        sa.Column("roles", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("paths", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "effect IN ('allow', 'deny', 'require_approval')", name=op.f("ck_policies_effect")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policies")),
        sa.UniqueConstraint("name", name=op.f("uq_policies_name")),
    )
    op.bulk_insert(
        policies,
        [
            {"id": uuid.uuid4(), "paths": [], "conditions": [], "enabled": True, **policy}
            for policy in DEFAULT_POLICIES
        ],
    )


def downgrade() -> None:
    op.drop_table("policies")
