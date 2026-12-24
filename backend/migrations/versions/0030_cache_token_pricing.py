"""Record cached input tokens and price them separately; existing rows unchanged."""
from alembic import op
import sqlalchemy as sa

revision = '0030_cache_token_pricing'
down_revision = '0029_trusted_management_proxy'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('model_prices', sa.Column('cached_input_per_million', sa.Numeric(18, 8)))
    op.add_column('model_prices', sa.Column('cache_write_per_million', sa.Numeric(18, 8)))
    op.add_column('usage_records', sa.Column('cached_input_tokens', sa.Integer()))
    op.add_column('usage_records', sa.Column('cache_write_tokens', sa.Integer()))


def downgrade():
    op.drop_column('usage_records', 'cache_write_tokens')
    op.drop_column('usage_records', 'cached_input_tokens')
    op.drop_column('model_prices', 'cache_write_per_million')
    op.drop_column('model_prices', 'cached_input_per_million')
