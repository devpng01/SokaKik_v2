# app/config.py
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = f"sqlite:///{ROOT.joinpath('data','sokakik.db').as_posix()}"

class BaseConfig:
    SQLALCHEMY_DATABASE_URI = os.getenv("SOKAKIK_DATABASE_URL", DEFAULT_DB)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = os.getenv("SOKAKIK_SECRET_KEY", "dev-secret")
