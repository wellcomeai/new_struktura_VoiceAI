"""Add silence_duration_ms to yandex_assistant_configs

Пауза перед ответом Яндекс-ассистента — server_vad silence_duration_ms
Realtime API (Speech Realtime Max TTS Live). Пресеты в кабинете: 300 / 500 /
800 мс, NULL — 500 мс. На проде колонку добавляет шаг схемы на старте
(app.py), миграция — для чистых баз.

Revision ID: add_yandex_silence_duration
Revises: None
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = 'add_yandex_silence_duration'
down_revision = None
branch_labels = None
depends_on = None


def _has_column(bind, table: str, column: str) -> bool:
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return False
    return any(c["name"] == column for c in inspector.get_columns(table))


def upgrade():
    bind = op.get_bind()
    if _has_column(bind, "yandex_assistant_configs", "silence_duration_ms"):
        return
    op.add_column(
        "yandex_assistant_configs",
        sa.Column("silence_duration_ms", sa.Integer(), nullable=True, server_default="500"),
    )


def downgrade():
    bind = op.get_bind()
    if not _has_column(bind, "yandex_assistant_configs", "silence_duration_ms"):
        return
    op.drop_column("yandex_assistant_configs", "silence_duration_ms")
