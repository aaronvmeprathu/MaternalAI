"""add clinical lifecycle persistence foundation

Revision ID: 8f3b4e7c1a2d
Revises: d5d525d02ad2
Create Date: 2026-12-25 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8f3b4e7c1a2d"
down_revision: Union[str, None] = "d5d525d02ad2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("clinical_records") as batch:
        batch.add_column(sa.Column("finalized_by_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False))
        batch.add_column(sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
        batch.create_foreign_key("fk_clinical_records_finalized_by_user", "users", ["finalized_by_user_id"], ["id"], ondelete="SET NULL")
        batch.create_check_constraint("ck_clinical_record_revision_positive", "revision > 0")
        batch.create_check_constraint("ck_clinical_record_status_valid", "status IN ('draft', 'in_review', 'reviewed', 'finalized')")

    with op.batch_alter_table("clinical_values") as batch:
        batch.add_column(sa.Column("verified_by_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key("fk_clinical_values_verified_by_user", "users", ["verified_by_user_id"], ["id"], ondelete="SET NULL")
        batch.create_check_constraint(
            "ck_clinical_value_verification_status_valid",
            "verification_status IN ('unverified', 'verified_original', 'corrected', 'verified_corrected', 'missing', 'verified_missing', 'invalid_or_unresolved')",
        )

    op.create_table(
        "clinical_record_lifecycle_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("clinical_record_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["clinical_record_id"], ["clinical_records.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_clinical_record_lifecycle_record_created", "clinical_record_lifecycle_events", ["clinical_record_id", "created_at"], unique=False)

    op.create_table(
        "clinical_value_verification_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("clinical_value_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["clinical_value_id"], ["clinical_values.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_clinical_value_verification_value_created", "clinical_value_verification_events", ["clinical_value_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_clinical_value_verification_value_created", table_name="clinical_value_verification_events")
    op.drop_table("clinical_value_verification_events")
    op.drop_index("ix_clinical_record_lifecycle_record_created", table_name="clinical_record_lifecycle_events")
    op.drop_table("clinical_record_lifecycle_events")

    with op.batch_alter_table("clinical_values") as batch:
        batch.drop_constraint("ck_clinical_value_verification_status_valid", type_="check")
        batch.drop_constraint("fk_clinical_values_verified_by_user", type_="foreignkey")
        batch.drop_column("verified_at")
        batch.drop_column("verified_by_user_id")

    with op.batch_alter_table("clinical_records") as batch:
        batch.drop_constraint("ck_clinical_record_status_valid", type_="check")
        batch.drop_constraint("ck_clinical_record_revision_positive", type_="check")
        batch.drop_constraint("fk_clinical_records_finalized_by_user", type_="foreignkey")
        batch.drop_column("revision")
        batch.drop_column("updated_at")
        batch.drop_column("finalized_at")
        batch.drop_column("finalized_by_user_id")
