"""Discovery fields and metadata revision history."""
from alembic import op
revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

def upgrade():
    op.execute('''ALTER TABLE datasets ADD COLUMN discovery jsonb NOT NULL DEFAULT '{}'::jsonb''')
    op.execute('''CREATE INDEX datasets_discovery_gin ON datasets USING gin(discovery jsonb_path_ops)''')
    op.execute('''CREATE TABLE dataset_revisions (
        provider text NOT NULL, identifier text NOT NULL, metadata_hash text NOT NULL,
        metadata jsonb NOT NULL, source_url text NOT NULL, observed_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(provider,identifier,metadata_hash),
        FOREIGN KEY(provider,identifier) REFERENCES datasets(provider,identifier))''')
    op.execute('''INSERT INTO dataset_revisions(provider,identifier,metadata_hash,metadata,source_url)
        SELECT provider,identifier,metadata_hash,metadata,source_url FROM datasets''')

def downgrade():
    op.execute('DROP TABLE dataset_revisions')
    op.execute('DROP INDEX datasets_discovery_gin')
    op.execute('ALTER TABLE datasets DROP COLUMN discovery')
