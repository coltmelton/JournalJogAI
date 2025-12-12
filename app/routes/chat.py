from __future__ import annotations

from typing import Any, Dict, List

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user

from ..extensions import db

chat_bp = Blueprint("chat", __name__, url_prefix="/api")


@chat_bp.post("/chat")
def chat() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    messages: List[Dict[str, str]] = payload.get("messages") or []

    if not messages or not isinstance(messages, list):
        return jsonify({"error": "Provide at least one chat message."}), 400

    client = current_app.config["LLAMA_CLIENT"]

    try:
        response_text = client.chat(messages)
        return jsonify({"response": response_text})
    except Exception as exc:
        current_app.logger.exception("Chat request failed.")
        status_code = getattr(getattr(exc, "response", None), "status_code", 502)
        details = getattr(exc, "details", str(exc))
        return (
            jsonify(
                {
                    "error": "AI provider request failed.",
                    "details": details,
                }
            ),
            status_code or 502,
        )


@chat_bp.post("/coach")
def coach() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    messages: List[Dict[str, str]] = payload.get("messages") or []

    if not messages or not isinstance(messages, list):
        return jsonify({"error": "Provide at least one chat message."}), 400

    client = current_app.config["LLAMA_CLIENT"]

    try:
        override_model = (
            client.openai_model
            if getattr(client, "provider", "") == "openai"
            else "openhermes"
        )
        response_text = client.chat_with_model(override_model, messages)
        return jsonify({"response": response_text})
    except Exception as exc:
        current_app.logger.exception("Coach request failed.")
        status_code = getattr(getattr(exc, "response", None), "status_code", 502)
        details = getattr(exc, "details", str(exc))
        return (
            jsonify(
                {
                    "error": "Unable to reach Journal Buddy right now.",
                    "details": details,
                }
            ),
            status_code or 502,
        )


@chat_bp.post("/insights")
def insights() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    journal_text: str = (payload.get("journal") or "").strip()

    if len(journal_text) < 40:
        return (
            jsonify(
                {
                    "error": "Provide at least 40 characters of journal text for insights.",
                }
            ),
            400,
        )

    client = current_app.config["LLAMA_CLIENT"]

    try:
        insight_payload = client.insights(journal_text)

        if getattr(current_user, "is_authenticated", False):
            profile_clues = client.extract_profile_clues(journal_text)
            if profile_clues:
                profile = current_user.ensure_profile()
                updated = False
                for key, payload in profile_clues.items():
                    if not isinstance(payload, dict):
                        continue
                    value = payload.get("value")
                    confidence = payload.get("confidence") or 0
                    if not value:
                        continue
                    if isinstance(value, str):
                        value = value.strip()
                    if confidence < 0.6 or not value:
                        continue
                    if key == "age":
                        try:
                            value = int(value)
                        except (ValueError, TypeError):
                            continue
                    existing = getattr(profile, key, None)
                    if value == existing:
                        continue
                    setattr(profile, key, value)
                    profile.updated_from_journal = True
                    updated = True
                if updated:
                    db.session.commit()

        return jsonify(insight_payload)
    except Exception as exc:
        current_app.logger.exception("Insight request failed.")
        status_code = getattr(getattr(exc, "response", None), "status_code", 502)
        details = getattr(exc, "details", str(exc))
        return (
            jsonify(
                {
                    "error": "Unable to generate insights.",
                    "details": details,
                }
            ),
            status_code or 502,
        )


@chat_bp.post("/transcribe")
def transcribe() -> Any:
    file = request.files.get("audio")
    if not file or file.filename == "":
        return jsonify({"error": "Provide an audio file in the 'audio' field."}), 400

    speech_client = current_app.config.get("SPEECH_CLIENT")
    if speech_client is None:
        return (
            jsonify({"error": "Speech-to-text is disabled on this server."}),
            503,
        )

    try:
        transcript = speech_client.transcribe(file)
        if not transcript:
            return jsonify({"error": "Could not detect speech in the recording."}), 422
        return jsonify({"transcript": transcript})
    except Exception as exc:
        current_app.logger.exception("Transcription failed.")
        status_code = getattr(getattr(exc, "response", None), "status_code", 502)
        return (
            jsonify({"error": "Transcription failed.", "details": str(exc)}),
            status_code or 502,
        )
