"""Create the current Marathon schema (base, replaces 0001-0014)."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None
live_tables = (
    'module_types', 'workflows', 'workflow_versions', 'workflow_modules',
    'workflow_connections', 'workers', 'assets', 'jobs', 'job_assets',
    'asset_history', 'log_lines', 'users', 'object_shares',
)


# FUNC
def upgrade() -> None:
    """Create the complete current Marathon schema."""
    op.create_table(
        'auth_codes',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('code_hash', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id', name='auth_codes_pkey'),
    )

    op.create_table(
        'auth_failures',
        sa.Column('id', sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('failed_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id', name='auth_failures_pkey'),
    )

    op.create_table(
        'auth_locks',
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('locked_until', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('email', name='auth_locks_pkey'),
    )

    op.create_table(
        'module_types',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('category', sa.Text(), nullable=False),
        sa.Column('icon', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('has_input', sa.Boolean(), nullable=False),
        sa.Column('outputs', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('settings', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('execution', sa.Text(), nullable=False, server_default=sa.text("'none'::text")),
        sa.PrimaryKeyConstraint('id', name='module_types_pkey'),
        sa.CheckConstraint("execution = ANY (ARRAY['worker'::text, 'engine'::text, 'none'::text])", name='ck_module_types_execution'),
    )

    op.create_table(
        'settings',
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('value', postgresql.JSONB(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('key', name='settings_pkey'),
    )

    op.create_table(
        'users',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('display_name', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('role', sa.Text(), nullable=False),
        sa.Column('external_subject', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='users_pkey'),
        sa.UniqueConstraint('email', name='uq_users_email'),
        sa.UniqueConstraint('external_subject', name='uq_users_external_subject'),
        sa.CheckConstraint("role = ANY (ARRAY['user'::text, 'admin'::text])", name='ck_users_role'),
    )

    op.create_table(
        'workers',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('ip_address', sa.Text(), nullable=True),
        sa.Column('capabilities', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('client_version', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('last_seen', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('skills', postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('online', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('token_hash', sa.Text(), nullable=True),
        sa.Column('approved', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('availability_config', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('availability_revision', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('client_available', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('availability_reason', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.PrimaryKeyConstraint('id', name='workers_pkey'),
        sa.UniqueConstraint('token_hash', name='uq_workers_token_hash'),
        sa.CheckConstraint("status = ANY (ARRAY['ready'::text, 'draining'::text, 'stopping'::text, 'stopped'::text])", name='ck_workers_status'),
    )

    op.create_table(
        'edit_locks',
        sa.Column('object_type', sa.Text(), nullable=False),
        sa.Column('object_id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('object_type', 'object_id', name='pk_edit_locks'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_edit_locks_user_id_users', ondelete='CASCADE'),
        sa.CheckConstraint("object_type = ANY (ARRAY['workflow'::text, 'macro'::text])", name='ck_edit_locks_object_type'),
    )

    op.create_table(
        'macros',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('owner_user_id', sa.Text(), nullable=True),
        sa.Column('current_version', sa.Integer(), nullable=False),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id', name='macros_pkey'),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], name='fk_macros_owner_user_id_users', ondelete='SET NULL'),
    )

    op.create_table(
        'object_events',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('object_type', sa.Text(), nullable=False),
        sa.Column('object_id', sa.Text(), nullable=False),
        sa.Column('ts', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('actor_user_id', sa.Text(), nullable=True),
        sa.Column('actor_name', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('id', name='object_events_pkey'),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], name='fk_object_events_actor_user_id_users', ondelete='SET NULL'),
    )

    op.create_table(
        'object_shares',
        sa.Column('object_type', sa.Text(), nullable=False),
        sa.Column('object_id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=True),
        sa.Column('access', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_object_shares_user_id_users', ondelete='CASCADE'),
        sa.CheckConstraint("access = ANY (ARRAY['view'::text, 'use'::text, 'edit'::text])", name='ck_object_shares_access'),
        sa.CheckConstraint("object_type = ANY (ARRAY['workflow'::text, 'macro'::text])", name='ck_object_shares_object_type'),
    )

    op.create_table(
        'sessions',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('user_agent', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id', name='sessions_pkey'),
        sa.UniqueConstraint('token_hash', name='uq_sessions_token_hash'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_sessions_user_id_users', ondelete='CASCADE'),
    )

    op.create_table(
        'worker_control_sessions',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('worker_id', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('id', name='worker_control_sessions_pkey'),
        sa.UniqueConstraint('token_hash', name='uq_worker_control_sessions_token_hash'),
        sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name='worker_control_sessions_worker_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'worker_ephemeral_tokens',
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('worker_id', sa.Text(), nullable=False),
        sa.Column('purpose', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('consumed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('token_hash', name='worker_ephemeral_tokens_pkey'),
        sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name='worker_ephemeral_tokens_worker_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint("purpose = ANY (ARRAY['control_link'::text, 'presence'::text])", name='ck_worker_ephemeral_tokens_purpose'),
    )

    op.create_table(
        'workflows',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('current_version', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('schedule_every', sa.Integer(), nullable=True),
        sa.Column('schedule_unit', sa.Text(), nullable=True),
        sa.Column('schedule_start', sa.DateTime(timezone=True), nullable=True),
        sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pausing', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('last_assigned_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('schedule_waiting', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('run_started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('owner_user_id', sa.Text(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='workflows_pkey'),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], name='fk_workflows_owner_user_id_users', ondelete='SET NULL'),
        sa.CheckConstraint('schedule_every IS NULL AND schedule_unit IS NULL AND schedule_start IS NULL AND next_run_at IS NULL OR schedule_every IS NOT NULL AND schedule_unit IS NOT NULL AND schedule_start IS NOT NULL AND next_run_at IS NOT NULL', name='ck_workflows_schedule_complete'),
        sa.CheckConstraint('schedule_every IS NULL OR schedule_every >= 1', name='ck_workflows_schedule_every'),
        sa.CheckConstraint("schedule_unit IS NULL OR (schedule_unit = ANY (ARRAY['minutes'::text, 'hours'::text, 'days'::text, 'weeks'::text, 'months'::text]))", name='ck_workflows_schedule_unit'),
    )

    op.create_table(
        'assets',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('current_module_id', sa.Text(), nullable=True),
        sa.Column('step_status', sa.Text(), nullable=True),
        sa.Column('list_position', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('from_module_id', sa.Text(), nullable=True),
        sa.Column('from_output_id', sa.Text(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('wait_until', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='assets_pkey'),
        sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], name='assets_workflow_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint('attempts >= 0', name='ck_assets_attempts'),
        sa.CheckConstraint("status = ANY (ARRAY['pending'::text, 'in_progress'::text, 'done'::text, 'failed'::text, 'on_hold'::text])", name='ck_assets_status'),
        sa.CheckConstraint("step_status IS NULL OR (step_status = ANY (ARRAY['waiting'::text, 'running'::text]))", name='ck_assets_step_status'),
    )

    op.create_table(
        'jobs',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('module_id', sa.Text(), nullable=False),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('worker_id', sa.Text(), nullable=True),
        sa.Column('attempt', sa.Integer(), nullable=False, server_default=sa.text('1')),
        sa.Column('progress', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('output_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('type_id', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('version', sa.Integer(), nullable=True),
        sa.Column('settings', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('pickup_deadline', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name='jobs_pkey'),
        sa.ForeignKeyConstraint(['worker_id'], ['workers.id'], name='jobs_worker_id_fkey', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], name='jobs_workflow_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint('progress >= 0 AND progress <= 100', name='ck_jobs_progress'),
        sa.CheckConstraint("status = ANY (ARRAY['open'::text, 'assigned'::text, 'running'::text, 'cancelling'::text, 'succeeded'::text, 'failed'::text, 'cancelled'::text, 'interrupted'::text])", name='ck_jobs_status'),
    )

    op.create_table(
        'macro_versions',
        sa.Column('macro_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('definition', postgresql.JSONB(), nullable=False),
        sa.Column('created_by_user_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('macro_id', 'version', name='macro_versions_pkey'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], name='macro_versions_created_by_user_id_fkey', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['macro_id'], ['macros.id'], name='macro_versions_macro_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'watch_modules',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('module_id', sa.Text(), nullable=False),
        sa.Column('next_scan_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('last_scan_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('workflow_id', 'module_id', name='watch_modules_pkey'),
        sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], name='watch_modules_workflow_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'workflow_versions',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.PrimaryKeyConstraint('workflow_id', 'version', name='workflow_versions_pkey'),
        sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], name='workflow_versions_workflow_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'asset_history',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('asset_id', sa.Text(), nullable=False),
        sa.Column('ts', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('module_id', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name='asset_history_pkey'),
        sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name='asset_history_asset_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint("kind = ANY (ARRAY['success'::text, 'error'::text, 'info'::text])", name='ck_asset_history_kind'),
    )

    op.create_table(
        'job_assets',
        sa.Column('job_id', sa.Text(), nullable=False),
        sa.Column('asset_id', sa.Text(), nullable=False),
        sa.Column('output_id', sa.Text(), nullable=True),
        sa.Column('outcome', sa.Text(), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('job_id', 'asset_id', name='job_assets_pkey'),
        sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name='job_assets_asset_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name='job_assets_job_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint("outcome IS NULL OR (outcome = ANY (ARRAY['result'::text, 'error'::text, 'cancelled'::text, 'interrupted'::text]))", name='ck_job_assets_outcome'),
    )

    op.create_table(
        'log_lines',
        sa.Column('id', sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('module_id', sa.Text(), nullable=True),
        sa.Column('job_id', sa.Text(), nullable=True),
        sa.Column('ts', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('level', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('asset_id', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name='log_lines_pkey'),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name='log_lines_job_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], name='log_lines_workflow_id_fkey', ondelete='CASCADE'),
        sa.CheckConstraint("level = ANY (ARRAY['debug'::text, 'info'::text, 'warn'::text, 'error'::text])", name='ck_log_lines_level'),
    )

    op.create_table(
        'watch_files',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('module_id', sa.Text(), nullable=False),
        sa.Column('path', sa.Text(), nullable=False),
        sa.Column('size', sa.BigInteger(), nullable=False),
        sa.Column('mtime_ns', sa.BigInteger(), nullable=False),
        sa.Column('stable_since', sa.DateTime(timezone=True), nullable=False),
        sa.Column('asset_id', sa.Text(), nullable=True),
        sa.Column('missing_since', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('workflow_id', 'module_id', 'path', name='watch_files_pkey'),
        sa.ForeignKeyConstraint(['asset_id'], ['assets.id'], name='watch_files_asset_id_fkey', ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['workflow_id', 'module_id'], ['watch_modules.workflow_id', 'watch_modules.module_id'], name='watch_files_workflow_id_module_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'workflow_instances',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('macro_id', sa.Text(), nullable=False),
        sa.Column('macro_version', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('position_x', sa.Float(), nullable=False),
        sa.Column('position_y', sa.Float(), nullable=False),
        sa.Column('settings', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('locked', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.PrimaryKeyConstraint('workflow_id', 'version', 'id', name='workflow_instances_pkey'),
        sa.ForeignKeyConstraint(['macro_id', 'macro_version'], ['macro_versions.macro_id', 'macro_versions.version'], name='workflow_instances_macro_id_macro_version_fkey'),
        sa.ForeignKeyConstraint(['workflow_id', 'version'], ['workflow_versions.workflow_id', 'workflow_versions.version'], name='workflow_instances_workflow_id_version_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'workflow_modules',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('type_id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('position_x', sa.Float(), nullable=False),
        sa.Column('position_y', sa.Float(), nullable=False),
        sa.Column('settings', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('locked', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('description', sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column('instance_id', sa.Text(), nullable=True),
        sa.Column('block_id', sa.Text(), nullable=True),
        sa.Column('exits', postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.PrimaryKeyConstraint('workflow_id', 'version', 'id', name='workflow_modules_pkey'),
        sa.ForeignKeyConstraint(['type_id'], ['module_types.id'], name='workflow_modules_type_id_fkey'),
        sa.ForeignKeyConstraint(['workflow_id', 'version'], ['workflow_versions.workflow_id', 'workflow_versions.version'], name='workflow_modules_workflow_id_version_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'workflow_connections',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('source_module_id', sa.Text(), nullable=False),
        sa.Column('source_output_id', sa.Text(), nullable=False),
        sa.Column('target_module_id', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('workflow_id', 'version', 'source_module_id', 'source_output_id', name='workflow_connections_pkey'),
        sa.ForeignKeyConstraint(['workflow_id', 'version', 'source_module_id'], ['workflow_modules.workflow_id', 'workflow_modules.version', 'workflow_modules.id'], name='workflow_connections_workflow_id_version_source_module_id_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_id', 'version', 'target_module_id'], ['workflow_modules.workflow_id', 'workflow_modules.version', 'workflow_modules.id'], name='workflow_connections_workflow_id_version_target_module_id_fkey', ondelete='CASCADE'),
    )

    op.create_table(
        'workflow_instance_connections',
        sa.Column('workflow_id', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('source_id', sa.Text(), nullable=False),
        sa.Column('source_output_id', sa.Text(), nullable=False),
        sa.Column('target_id', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('workflow_id', 'version', 'source_id', 'source_output_id', name='workflow_instance_connections_pkey'),
        sa.ForeignKeyConstraint(['workflow_id', 'version', 'source_id'], ['workflow_instances.workflow_id', 'workflow_instances.version', 'workflow_instances.id'], name='workflow_instance_connections_workflow_id_version_source_i_fkey', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_id', 'version', 'target_id'], ['workflow_instances.workflow_id', 'workflow_instances.version', 'workflow_instances.id'], name='workflow_instance_connections_workflow_id_version_target_i_fkey', ondelete='CASCADE'),
    )

    op.create_index('ix_auth_codes_email_created_at', 'auth_codes', ['email', 'created_at'], unique=False)

    op.create_index('ix_auth_failures_email_failed_at', 'auth_failures', ['email', 'failed_at'], unique=False)

    op.create_index('ix_object_events_object', 'object_events', ['object_type', 'object_id', 'ts'], unique=False)

    op.create_index('ix_object_shares_user_id', 'object_shares', ['user_id'], unique=False)

    op.create_index('ux_object_shares_target', 'object_shares', ['object_type', 'object_id', sa.text("COALESCE(user_id, ''::text)")], unique=True)

    op.create_index('ix_sessions_user_id', 'sessions', ['user_id'], unique=False)

    op.create_index('ix_worker_control_sessions_worker_id', 'worker_control_sessions', ['worker_id'], unique=False)

    op.create_index('ix_worker_ephemeral_tokens_worker_id_expires_at', 'worker_ephemeral_tokens', ['worker_id', 'expires_at'], unique=False)

    op.create_index('ix_workflows_next_run_at', 'workflows', ['next_run_at'], unique=False)

    op.create_index('ix_workflows_owner_user_id', 'workflows', ['owner_user_id'], unique=False)

    op.create_index('ix_assets_workflow_id_current_module_id', 'assets', ['workflow_id', 'current_module_id'], unique=False)

    op.create_index('ix_assets_workflow_id_status', 'assets', ['workflow_id', 'status'], unique=False)

    op.create_index('ix_jobs_status', 'jobs', ['status'], unique=False)

    op.create_index('ix_jobs_worker_id_status', 'jobs', ['worker_id', 'status'], unique=False)

    op.create_index('ix_jobs_workflow_id_module_id', 'jobs', ['workflow_id', 'module_id'], unique=False)

    op.create_index('ix_watch_modules_next_scan_at', 'watch_modules', ['next_scan_at'], unique=False)

    op.create_index('ix_asset_history_asset_id_ts', 'asset_history', ['asset_id', 'ts'], unique=False)

    op.create_index('ix_job_assets_asset_id', 'job_assets', ['asset_id'], unique=False)

    op.create_index('ix_log_lines_asset_id', 'log_lines', ['asset_id'], unique=False)

    op.create_index('ix_log_lines_job_id', 'log_lines', ['job_id'], unique=False)

    op.create_index('ix_log_lines_workflow_id_module_id_ts', 'log_lines', ['workflow_id', 'module_id', 'ts'], unique=False)

    op.create_index('ix_watch_files_asset_id', 'watch_files', ['asset_id'], unique=False)

    op.create_index('ix_workflow_instances_macro_id_macro_version', 'workflow_instances', ['macro_id', 'macro_version'], unique=False)

    op.execute(sa.text("UPDATE macros SET archived_at = NULL WHERE id = 'watchfolder'"))
    op.execute(sa.text(
        "CREATE FUNCTION marathon_notify_change() RETURNS trigger AS $$ "
        "BEGIN PERFORM pg_notify('marathon_changes', TG_TABLE_NAME); "
        "RETURN NULL; END; $$ LANGUAGE plpgsql"
    ))
    for table in live_tables:
        op.execute(sa.text(
            f"CREATE TRIGGER marathon_live_{table}_write "
            f"AFTER INSERT OR DELETE ON {table} FOR EACH ROW "
            "EXECUTE FUNCTION marathon_notify_change()"
        ))
        op.execute(sa.text(
            f"CREATE TRIGGER marathon_live_{table}_update "
            f"AFTER UPDATE ON {table} FOR EACH ROW "
            "WHEN (OLD.* IS DISTINCT FROM NEW.*) "
            "EXECUTE FUNCTION marathon_notify_change()"
        ))


def downgrade() -> None:
    """Prevent removal of the current base schema."""
    raise RuntimeError("Die Basis-Migration lässt sich nicht zurücknehmen.")
