from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool

# Make the backend package importable when Alembic runs from backend/.
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
import app.models  # noqa: E402,F401  (registers all models on the metadata)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

cli_database_url = context.get_x_argument(as_dictionary=True).get("db_url")
database_url_setting = settings.database_url

if cli_database_url:
    # Tooling override (-x db_url=...) for local migration generation or
    # verification without live credentials. The application runtime always
    # uses the DB_* settings.
    database_url = cli_database_url
elif database_url_setting is not None:
    # Alembic needs the real password to connect. This string is never logged:
    # URL.render_as_string is used only to populate Alembic's private config.
    database_url = database_url_setting.render_as_string(hide_password=False)
elif context.is_offline_mode():
    # Offline mode only compiles SQL for the target dialect; no connection is
    # made and no credentials are needed.
    database_url = "postgresql+psycopg://"
else:
    raise RuntimeError(
        "Database is not configured. Set DB_HOST, DB_USER and DB_PASSWORD in "
        "backend/.env (or in the environment) before running Alembic."
    )

# configparser treats '%' specially, so escape it in URLs.
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without a DB connection (emit SQL)."""
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
