from __future__ import annotations

from pathlib import Path
from datetime import datetime, timedelta
from flask import Flask, render_template
from flask_cors import CORS
from flask_login import current_user, login_required

from .config import Settings, get_settings
from .extensions import db, login_manager
from .models import User, WaterLog, MoodLog  # noqa: F401
from .routes.auth import auth_bp
from .routes.chat import chat_bp
from .routes.journal import journal_bp
from .services import LlamaClient, SpeechClient


def create_app() -> Flask:
    """
    Application factory so the backend can be embedded in any host (Flask CLI,
    gunicorn, uvicorn via asgiref, etc.).
    """
    settings: Settings = get_settings()

    base_dir = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.config["SECRET_KEY"] = settings.secret_key
    app.config["SQLALCHEMY_DATABASE_URI"] = settings.database_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["APP_SETTINGS"] = settings
    default_model = (
        settings.openai_model if settings.llm_provider == "openai" else settings.llama_model
    )
    app.config["LLAMA_CLIENT"] = LlamaClient(
        base_url=settings.llama_api_base,
        model=default_model,
        timeout=settings.llama_timeout,
        provider=settings.llm_provider,
        openai_api_key=settings.openai_api_key,
        openai_base_url=settings.openai_base_url,
        openai_model=settings.openai_model,
        openai_org=settings.openai_org,
        openai_project=settings.openai_project,
    )
    db.init_app(app)
    login_manager.init_app(app)

    speech_client = None
    if settings.stt_enabled:
        try:
            if settings.stt_provider == "openai":
                speech_client = SpeechClient(
                    provider="openai",
                    openai_api_key=settings.openai_api_key,
                    openai_base_url=settings.openai_base_url,
                    openai_model=settings.stt_openai_model,
                )
            else:
                speech_client = SpeechClient(
                    provider="local",
                    model_size=settings.stt_model_size,
                    model_dir=settings.stt_model_dir,
                )
        except Exception as exc:  # pragma: no cover - logged for visibility
            app.logger.warning("Speech client not initialized: %s", exc)
    app.config["SPEECH_CLIENT"] = speech_client

    CORS(app, resources={r"/api/*": {"origins": settings.cors_origins}})

    app.register_blueprint(chat_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(journal_bp)

    with app.app_context():
        db.create_all()

    @app.get("/")
    @login_required
    def journal_home() -> str:
        current_user.ensure_profile()
        feature_prefs = current_user.ensure_features()
        db.session.commit()
        return render_template("index.html", active_page="journal", feature_prefs=feature_prefs)

    @app.get("/settings")
    @login_required
    def settings() -> str:
        current_user.ensure_profile()
        feature_prefs = current_user.ensure_features()
        db.session.commit()
        profile_fields = [
            {"key": "location", "label": "Location", "type": "text"},
            {"key": "race", "label": "Heritage / Race", "type": "text"},
            {"key": "age", "label": "Age", "type": "number"},
            {"key": "gender", "label": "Gender Identity", "type": "text"},
            {"key": "pronouns", "label": "Pronouns", "type": "text"},
            {"key": "occupation", "label": "Occupation", "type": "text"},
            {"key": "height_cm", "label": "Height (cm)", "type": "number"},
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number"},
        ]
        profile = current_user.profile
        profile_values = {
            field["key"]: getattr(profile, field["key"]) if profile else ""
            for field in profile_fields
        }
        return render_template(
            "settings.html",
            active_page="settings",
            profile=profile,
            profile_values=profile_values,
            profile_fields=profile_fields,
            feature_prefs=feature_prefs,
        )

    @app.get("/analytics")
    @login_required
    def analytics_page() -> str:
        current_user.ensure_profile()
        feature_prefs = current_user.ensure_features()
        db.session.commit()
        thirty_days_ago = datetime.utcnow().date() - timedelta(days=30)
        available_rows = (
            db.session.query(WaterLog.entry_date)
            .filter(
                WaterLog.user_id == current_user.id,
                WaterLog.entry_date >= thirty_days_ago,
            )
            .distinct()
            .order_by(WaterLog.entry_date.desc())
            .all()
        )
        available_dates = [row[0].isoformat() for row in available_rows]
        mood_rows = (
            db.session.query(MoodLog.entry_date)
            .filter(
                MoodLog.user_id == current_user.id,
                MoodLog.entry_date >= thirty_days_ago,
            )
            .distinct()
            .order_by(MoodLog.entry_date.desc())
            .all()
        )
        mood_dates = [row[0].isoformat() for row in mood_rows]
        return render_template(
            "analytics.html",
            active_page="analytics",
            available_dates=available_dates,
             mood_dates=mood_dates,
            feature_prefs=feature_prefs,
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "model": settings.llama_model}

    return app
