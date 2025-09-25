# app/models.py
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime
from sqlalchemy.ext.declarative import declared_attr
from app import db


class BaseModel(db.Model):
    __abstract__ = True

    @declared_attr
    def id(cls):
        return Column(Integer, primary_key=True, autoincrement=True)


class JobRun(BaseModel):
    __tablename__ = "job_runs"

    task = Column(String(80), nullable=False, default="predict")
    status = Column(String(30), nullable=False, default="queued")  # queued, running, success, failed
    meta_json = Column(Text, nullable=True)  # stored as TEXT (SQLite); can switch to JSON in PG
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<JobRun {self.id} {self.task} {self.status}>"

    def to_dict(self, parse_meta=True):
        out = {
            "id": self.id,
            "task": self.task,
            "status": self.status,
            "meta_json": self.meta_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
        if parse_meta:
            try:
                import json
                out["meta"] = json.loads(self.meta_json) if isinstance(self.meta_json, str) else self.meta_json
            except Exception:
                out["meta"] = self.meta_json
        return out


class Match(db.Model):
    __tablename__ = "matches"

    id = db.Column(db.Integer, primary_key=True)
    league = db.Column(db.String(32), index=True, nullable=False)
    season = db.Column(db.String(16), index=True, nullable=False)
    round_number = db.Column(db.Integer, index=True)
    home_team = db.Column(db.String(128), index=True, nullable=False)
    away_team = db.Column(db.String(128), index=True, nullable=False)
    scheduled_utc = db.Column(db.DateTime, index=True, nullable=True)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    result = db.Column(db.String(4), nullable=True)
    odds_home = db.Column(db.Float, nullable=True)
    odds_draw = db.Column(db.Float, nullable=True)
    odds_away = db.Column(db.Float, nullable=True)
    odds_over_2_5 = db.Column(db.Float, nullable=True)
    odds_under_2_5 = db.Column(db.Float, nullable=True)
    ah_line = db.Column(db.Float, nullable=True)
    odds_ah_home = db.Column(db.Float, nullable=True)
    odds_ah_away = db.Column(db.Float, nullable=True)
    source = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UnderstatTeam(db.Model):
    __tablename__ = "understat_stats"

    id = db.Column(db.Integer, primary_key=True)
    league = db.Column(db.String(32), index=True, nullable=False)
    season = db.Column(db.String(16), index=True, nullable=False)
    team = db.Column(db.String(128), index=True, nullable=False)
    m = db.Column(db.Integer)
    w = db.Column(db.Integer)
    d = db.Column(db.Integer)
    l = db.Column(db.Integer)
    g = db.Column(db.Integer)
    ga = db.Column(db.Integer)
    pts = db.Column(db.Integer)
    xg = db.Column(db.Float)
    xga = db.Column(db.Float)
    xpts = db.Column(db.Float)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Prediction(db.Model):
    __tablename__ = "predictions"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey("matches.id", ondelete="CASCADE"), index=True, nullable=False)
    market = db.Column(db.String(32), index=True, nullable=False)
    model_version = db.Column(db.String(64), nullable=False)
    prob_home = db.Column(db.Float, nullable=True)
    prob_draw = db.Column(db.Float, nullable=True)
    prob_away = db.Column(db.Float, nullable=True)
    prob_yes = db.Column(db.Float, nullable=True)
    confidence = db.Column(db.String(16), index=True)
    notes = db.Column(db.String(512), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ValueBet(db.Model):
    __tablename__ = "value_bets"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey("matches.id", ondelete="CASCADE"), index=True, nullable=False)
    market = db.Column(db.String(32), nullable=False)
    selection = db.Column(db.String(64), nullable=False)
    odds = db.Column(db.Float, nullable=False)
    implied = db.Column(db.Float, nullable=False)
    model_prob = db.Column(db.Float, nullable=False)
    ev = db.Column(db.Float, nullable=False)
    stake = db.Column(db.Float, nullable=True)
    result = db.Column(db.String(16), nullable=True)
    profit = db.Column(db.Float, nullable=True)
    round_number = db.Column(db.Integer, index=True, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)


class ModelVersion(db.Model):
    __tablename__ = "model_versions"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    market = db.Column(db.String(32), nullable=False)
    metadata_json = db.Column(db.String(1024), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class EventLog(db.Model):
    __tablename__ = "event_logs"

    id = db.Column(db.Integer, primary_key=True)
    level = db.Column(db.String(16), index=True, nullable=False)
    message = db.Column(db.String(1024), nullable=False)
    meta = db.Column(db.String(2048), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
