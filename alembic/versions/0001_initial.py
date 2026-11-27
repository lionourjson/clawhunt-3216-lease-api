"""租约接口初始 schema。

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def audit_columns():
    return [sa.Column("org_id", sa.String(64), nullable=False),
            sa.Column("site_id", sa.String(64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("created_by", sa.String(64)),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True))]


def upgrade():
    op.create_table("tenant_companies", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False), *audit_columns())
    op.create_index("ix_tenant_companies_org_id", "tenant_companies", ["org_id"])
    op.create_index("ix_tenant_companies_site_id", "tenant_companies", ["site_id"])
    op.create_table("contracts", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False), sa.Column("status", sa.String(24), nullable=False), *audit_columns())
    op.create_index("ix_contracts_tenant_id", "contracts", ["tenant_id"])
    op.create_index("ix_contracts_org_id", "contracts", ["org_id"])
    op.create_index("ix_contracts_site_id", "contracts", ["site_id"])
    op.create_table("workstations", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False), *audit_columns())
    op.create_index("ix_workstations_org_id", "workstations", ["org_id"])
    op.create_index("ix_workstations_site_id", "workstations", ["site_id"])
    op.create_table("leases", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False), sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False), sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False), *audit_columns())
    op.create_index("ix_leases_tenant_id", "leases", ["tenant_id"])
    op.create_index("ix_leases_contract_id", "leases", ["contract_id"])
    op.create_index("ix_leases_org_id", "leases", ["org_id"])
    op.create_index("ix_leases_site_id", "leases", ["site_id"])
    op.create_table("lease_workstations", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("lease_id", sa.Uuid(), sa.ForeignKey("leases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workstation_id", sa.Uuid(), sa.ForeignKey("workstations.id"), nullable=False), *audit_columns(),
        sa.UniqueConstraint("workstation_id", "lease_id", name="uq_lease_station_pair"))
    op.create_index("ix_lease_workstations_workstation_id", "lease_workstations", ["workstation_id"])
    op.create_index("ix_lease_workstations_org_id", "lease_workstations", ["org_id"])
    op.create_index("ix_lease_workstations_site_id", "lease_workstations", ["site_id"])
    op.create_table("outbox_events", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("event_type", sa.String(80), nullable=False), sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("payload", sa.String(4000), nullable=False), *audit_columns())
    op.create_index("ix_outbox_events_org_id", "outbox_events", ["org_id"])
    op.create_index("ix_outbox_events_site_id", "outbox_events", ["site_id"])


def downgrade():
    op.drop_table("outbox_events")
    op.drop_table("lease_workstations")
    op.drop_table("leases")
    op.drop_table("workstations")
    op.drop_table("contracts")
    op.drop_table("tenant_companies")
