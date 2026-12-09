"""Operational metadata catalogue."""
from alembic import op
revision = '0001'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    op.execute('''CREATE TABLE providers (id text PRIMARY KEY, source_url text NOT NULL, last_success timestamptz, last_error text)''')
    op.execute('''CREATE TABLE datasets (
        provider text NOT NULL REFERENCES providers(id), identifier text NOT NULL,
        title text, description text, source_url text NOT NULL, source_updated text,
        coverage geometry(Geometry,4326), temporal_start timestamptz, temporal_end timestamptz,
        metadata jsonb NOT NULL, metadata_hash text NOT NULL, active boolean NOT NULL DEFAULT true,
        seen_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(provider,identifier))''')
    op.execute('CREATE INDEX datasets_coverage_gist ON datasets USING gist (coverage)')
    op.execute('CREATE INDEX datasets_temporal_idx ON datasets (temporal_start, temporal_end)')
    op.execute('CREATE INDEX datasets_active_provider_idx ON datasets (provider, active)')
    op.execute('CREATE INDEX datasets_metadata_gin ON datasets USING gin (metadata jsonb_path_ops)')

def downgrade():
    op.execute('DROP TABLE datasets')
    op.execute('DROP TABLE providers')
