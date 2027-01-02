"""engineering team index and monitoring"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Columns are added directly, never by making a table anew: SQLite would then delete the rows that point to it.
    op.create_table('model_calls',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('task_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
    sa.Column('agent', sa.String(length=40), nullable=False),
    sa.Column('route', sa.String(length=120), nullable=False),
    sa.Column('problem', sa.String(length=20), nullable=False),
    sa.Column('tokens_in', sa.Integer(), nullable=False),
    sa.Column('tokens_out', sa.Integer(), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['task_id'], ['engineering_tasks.id'], name=op.f('fk_model_calls_task_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_model_calls'))
    )
    with op.batch_alter_table('model_calls', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_model_calls_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_model_calls_task_id'), ['task_id'], unique=False)

    op.create_table('task_steps',
    sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('task_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('agent', sa.String(length=20), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('instructions', sa.Text(), nullable=False),
    sa.Column('files', sa.JSON(), nullable=False),
    sa.Column('depends_on', sa.JSON(), nullable=False),
    sa.Column('priority', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('checkpoint', sa.String(length=64), nullable=False),
    sa.Column('result', sa.Text(), nullable=False),
    sa.Column('findings', sa.JSON(), nullable=False),
    sa.Column('started_at', sa.BigInteger(), nullable=True),
    sa.Column('finished_at', sa.BigInteger(), nullable=True),
    sa.ForeignKeyConstraint(['task_id'], ['engineering_tasks.id'], name=op.f('fk_task_steps_task_id'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_task_steps'))
    )
    with op.batch_alter_table('task_steps', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_task_steps_task_id'), ['task_id'], unique=False)

    op.add_column('engineering_tasks', sa.Column('options', sa.JSON(), nullable=False, server_default='{}'))
    op.add_column('engineering_tasks', sa.Column('ci', sa.JSON(), nullable=True))

    op.add_column('project_notes', sa.Column('files', sa.JSON(), nullable=False, server_default='[]'))
    op.add_column('project_notes', sa.Column('outdated', sa.Boolean(), nullable=False, server_default=sa.false()))

    op.add_column('projects', sa.Column('sync', sa.JSON(), nullable=True))
    op.add_column('projects', sa.Column('libraries', sa.JSON(), nullable=True))

    op.add_column('tool_executions', sa.Column('agent', sa.String(length=20), nullable=False, server_default='engineer'))



def downgrade() -> None:
    op.drop_column('tool_executions', 'agent')

    op.drop_column('projects', 'libraries')
    op.drop_column('projects', 'sync')

    op.drop_column('project_notes', 'outdated')
    op.drop_column('project_notes', 'files')

    op.drop_column('engineering_tasks', 'ci')
    op.drop_column('engineering_tasks', 'options')

    with op.batch_alter_table('task_steps', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_task_steps_task_id'))

    op.drop_table('task_steps')
    with op.batch_alter_table('model_calls', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_model_calls_task_id'))
        batch_op.drop_index(batch_op.f('ix_model_calls_created_at'))

    op.drop_table('model_calls')
