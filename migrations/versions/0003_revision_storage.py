"""Keep old revisions once; current documents remain in datasets."""
from alembic import op
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

def upgrade():
    op.execute('''DELETE FROM dataset_revisions r USING datasets d WHERE r.provider=d.provider AND r.identifier=d.identifier AND r.metadata_hash=d.metadata_hash''')

def downgrade():
    op.execute('''INSERT INTO dataset_revisions(provider,identifier,metadata_hash,metadata,source_url) SELECT provider,identifier,metadata_hash,metadata,source_url FROM datasets ON CONFLICT DO NOTHING''')
