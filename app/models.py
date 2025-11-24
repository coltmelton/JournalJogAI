from __future__ import annotations

from datetime import datetime
from typing import Any

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False, default="")
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    profile = db.relationship(
        "UserProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    journals = db.relationship(
        "JournalEntry",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    tasks = db.relationship(
        "Task",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    water_logs = db.relationship(
        "WaterLog",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    mood_logs = db.relationship(
        "MoodLog",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    feature_settings = db.relationship(
        "UserFeaturePreference",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def ensure_name(self) -> None:
        if not self.name:
            self.name = self.email.split("@")[0].replace(".", " ").title()

    def ensure_profile(self) -> "UserProfile":
        if not self.profile:
            self.profile = UserProfile()
        return self.profile

    def ensure_features(self) -> "UserFeaturePreference":
        if not self.feature_settings:
            self.feature_settings = UserFeaturePreference()
        return self.feature_settings


class UserProfile(db.Model):
    __tablename__ = "user_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    location = db.Column(db.String(255), default="")
    race = db.Column(db.String(120), default="")
    age = db.Column(db.Integer, nullable=True)
    gender = db.Column(db.String(120), default="")
    occupation = db.Column(db.String(255), default="")
    pronouns = db.Column(db.String(60), default="")
    notes = db.Column(db.Text, default="")
    height_cm = db.Column(db.Float, nullable=True)
    weight_kg = db.Column(db.Float, nullable=True)
    updated_from_journal = db.Column(db.Boolean, default=False, nullable=False)
    user = db.relationship("User", back_populates="profile")


class UserFeaturePreference(db.Model):
    __tablename__ = "user_feature_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    mic_enabled = db.Column(db.Boolean, default=True, nullable=False)
    tasks_enabled = db.Column(db.Boolean, default=True, nullable=False)
    water_enabled = db.Column(db.Boolean, default=True, nullable=False)
    water_goal_liters = db.Column(db.Float, nullable=True)
    background_key = db.Column(db.String(50), default="trees", nullable=False)

    user = db.relationship("User", back_populates="feature_settings")


class JournalEntry(db.Model):
    __tablename__ = "journal_entries"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    summary = db.Column(db.Text, default="", nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    user = db.relationship("User", back_populates="journals")
    mood_logs = db.relationship(
        "MoodLog",
        back_populates="entry",
        cascade="all, delete-orphan",
    )


class Task(db.Model):
    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False)
    summary = db.Column(db.String(255), nullable=False)
    due_date = db.Column(db.String(120), default="")
    is_completed = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", back_populates="tasks")


class WaterLog(db.Model):
    __tablename__ = "water_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    amount_liters = db.Column(db.Float, nullable=False)
    original_amount = db.Column(db.Float, nullable=False)
    original_unit = db.Column(db.String(32), nullable=False)
    original_text = db.Column(db.String(120), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", back_populates="water_logs")


class MoodLog(db.Model):
    __tablename__ = "mood_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    entry_id = db.Column(db.Integer, db.ForeignKey("journal_entries.id"), nullable=True, index=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    score = db.Column(db.Float, nullable=False)
    recorded_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", back_populates="mood_logs")
    entry = db.relationship("JournalEntry", back_populates="mood_logs")


@login_manager.user_loader
def load_user(user_id: str) -> Any:
    if user_id is None:
        return None
    return User.query.get(int(user_id))
