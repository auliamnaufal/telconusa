import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.database import Base, driver_url
from app.core import models as _core_models  # noqa: F401
from app.stock import models as _stock_models  # noqa: F401
from app.procurement import models as _procurement_models  # noqa: F401
from app.assets import models as _assets_models  # noqa: F401
from app.catalog import models as _catalog_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

db_url = driver_url(
    os.getenv(
        "DATABASE_URL",
        os.getenv("SCM_DATABASE_URL", "mysql+pymysql://telconusa:telconusa123@localhost:3306/telconusa_scm"),
    )
)
config.set_main_option("sqlalchemy.url", db_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=db_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
