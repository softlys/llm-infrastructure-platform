"""Keep configuration revisions and qualify usage counts."""

import sqlalchemy as sa
from alembic import op

revision = "48a12b56883e"
down_revision = "d54dd46fb874"


def upgrade() -> None:
    revisions = op.create_table(
        "model_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model_id", sa.Integer(), sa.ForeignKey("models.id"), nullable=False, index=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("config", sa.JSON(), nullable=False),
    )
    op.add_column("requests", sa.Column("model_version", sa.String(), nullable=True))
    op.add_column(
        "requests", sa.Column("usage_source", sa.String(), nullable=False, server_default="unknown")
    )
    # Carry existing aliases forward without attributing them to the migration operator.
    connection = op.get_bind()
    models = sa.Table("models", sa.MetaData(), autoload_with=connection)
    for row in connection.execute(sa.select(models)).mappings():
        snapshot = dict(row)
        values = {
            "model_id": snapshot.pop("id"),
            "created_at": snapshot.pop("created_at"),
            "config": snapshot,
        }
        connection.execute(revisions.insert().values(**values))


def downgrade() -> None:
    op.drop_column("requests", "usage_source")
    op.drop_column("requests", "model_version")
    op.drop_table("model_revisions")
