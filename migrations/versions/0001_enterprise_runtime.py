"""create enterprise runtime tables

Revision ID: 0001_enterprise_runtime
Revises:
Create Date: 2026-05-12
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0001_enterprise_runtime"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.String(128), nullable=False, index=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(48), nullable=False, index=True),
    )
    op.create_table(
        "tool_call_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("log_id", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(48), nullable=False, index=True),
        sa.Column("session_id", sa.String(128), nullable=False, index=True),
        sa.Column("intent", sa.String(64), nullable=False),
        sa.Column("agent", sa.String(128), nullable=False),
        sa.Column("trace_id", sa.String(128), nullable=False),
        sa.Column("tool", sa.String(128), nullable=False, index=True),
        sa.Column("status", sa.String(64), nullable=False, index=True),
        sa.Column("input_json", sa.Text(), nullable=False),
        sa.Column("output_json", sa.Text(), nullable=False),
    )
    op.create_table(
        "tickets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ticket_id", sa.String(64), nullable=False, index=True),
        sa.Column("status", sa.String(64), nullable=False, index=True),
        sa.Column("reason", sa.String(160), nullable=False),
        sa.Column("complaint_type", sa.String(80), nullable=False, index=True),
        sa.Column("priority", sa.String(32), nullable=False, index=True),
        sa.Column("handoff_required", sa.Boolean(), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=False, index=True),
        sa.Column("product_id", sa.String(128), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(48), nullable=False, index=True),
        sa.Column("updated_at", sa.String(48), nullable=False),
    )
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.String(128), nullable=False, index=True),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("source", sa.String(160), nullable=False, index=True),
        sa.Column("product_id", sa.String(128), nullable=False, index=True),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(48), nullable=False, index=True),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("audit_id", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.String(48), nullable=False, index=True),
        sa.Column("request_id", sa.String(128), nullable=False, index=True),
        sa.Column("tenant_id", sa.String(128), nullable=False, index=True),
        sa.Column("user_id", sa.String(128), nullable=False, index=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("action", sa.String(128), nullable=False, index=True),
        sa.Column("permission", sa.String(128), nullable=False, index=True),
        sa.Column("status", sa.String(64), nullable=False, index=True),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.String(128), nullable=False, index=True),
        sa.Column("kind", sa.String(80), nullable=False, index=True),
        sa.Column("status", sa.String(32), nullable=False, index=True),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("knowledge_version", sa.String(128), nullable=False, index=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(48), nullable=False, index=True),
        sa.Column("updated_at", sa.String(48), nullable=False, index=True),
    )
    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("version_id", sa.String(128), nullable=False, index=True),
        sa.Column("source", sa.String(160), nullable=False, index=True),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("job_id", sa.String(128), nullable=False, index=True),
        sa.Column("document_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(48), nullable=False, index=True),
        sa.Column("metadata_json", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("knowledge_versions")
    op.drop_table("jobs")
    op.drop_table("audit_events")
    op.drop_table("knowledge_documents")
    op.drop_table("tickets")
    op.drop_table("tool_call_logs")
    op.drop_table("conversation_messages")
