# migrations/env.py (snippet to set DB URL and metadata)
import os, sys
from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app import create_app, db  # ensure create_app returns app with config
app = create_app()
config = context.config
config.set_main_option("sqlalchemy.url", app.config["SQLALCHEMY_DATABASE_URI"])
fileConfig(config.config_file_name)
target_metadata = db.metadata
