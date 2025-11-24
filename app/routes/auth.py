from __future__ import annotations

from typing import Any, Dict

from flask import Blueprint, flash, redirect, render_template, request, url_for, jsonify
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import User, UserProfile, UserFeaturePreference

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup() -> Any:
    if request.method == "POST":
        form: Dict[str, str] = request.form or {}
        email = (form.get("email") or "").strip().lower()
        password = (form.get("password") or "").strip()
        confirm = (form.get("confirm_password") or "").strip()

        if not email or not password:
            flash("Email and password are required.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        elif User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "error")
        else:
            user = User(email=email)
            user.set_password(password)
            user.ensure_name()
            user.profile = UserProfile()
            user.feature_settings = UserFeaturePreference()
            db.session.add(user)
            db.session.commit()
            flash("Account created! You can sign in now.", "success")
            return redirect(url_for("auth.login"))

    return render_template("auth/signup.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> Any:
    if request.method == "POST":
        form: Dict[str, str] = request.form or {}
        email = (form.get("email") or "").strip().lower()
        password = (form.get("password") or "").strip()

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            user.ensure_name()
            user.ensure_profile()
            user.ensure_features()
            db.session.commit()
            login_user(user)
            flash("Welcome back!", "success")
            next_url = request.args.get("next") or url_for("journal_home")
            return redirect(next_url)

        flash("Invalid credentials.", "error")

    return render_template("auth/login.html")


@auth_bp.post("/logout")
@login_required
def logout() -> Any:
    logout_user()
    flash("Signed out successfully.", "success")
    return redirect(url_for("auth.login"))
@auth_bp.post("/settings/profile")
@login_required
def settings_update_profile() -> Any:
    form: Dict[str, str] = request.form or {}
    action = form.get("action", "").strip()
    field = (form.get("field") or "").strip()
    value = (form.get("value") or "").strip()

    if action == "user":
        if field == "email":
            if not value:
                flash("Email cannot be empty.", "error")
            elif User.query.filter(User.email == value, User.id != current_user.id).first():
                flash("Another account already uses that email.", "error")
            else:
                current_user.email = value.lower()
                db.session.commit()
                flash("Email updated.", "success")
        elif field == "name":
            if not value:
                flash("Name cannot be empty.", "error")
            else:
                current_user.name = value
                db.session.commit()
                flash("Name updated.", "success")
    elif action == "profile":
        profile = current_user.ensure_profile()
        parsed_value: Any = value
        if field == "age":
            if value:
                try:
                    parsed_value = int(value)
                except ValueError:
                    flash("Age must be a number.", "error")
                    return redirect(url_for("settings"))
            else:
                parsed_value = None
        elif field in {"height_cm", "weight_kg"}:
            if value:
                normalized = value.replace(",", ".")
                try:
                    parsed_value = float(normalized)
                except ValueError:
                    flash("Please enter a number for that field.", "error")
                    return redirect(url_for("settings"))
                if parsed_value <= 0:
                    flash("Please enter a positive value.", "error")
                    return redirect(url_for("settings"))
            else:
                parsed_value = None
        setattr(profile, field, parsed_value)
        db.session.commit()
        flash(f"{field.replace('_', ' ').title()} updated.", "success")
    elif action == "feature":
        prefs = current_user.ensure_features()
        normalized = (value or "").strip().lower()
        state = normalized in {"1", "true", "on", "yes"}
        if field == "mic_enabled":
            prefs.mic_enabled = state
            db.session.commit()
            flash(f"Voice capture {'enabled' if state else 'disabled'}.", "success")
        elif field == "tasks_enabled":
            prefs.tasks_enabled = state
            db.session.commit()
            flash(f"Task list {'enabled' if state else 'disabled'}.", "success")
        elif field == "water_enabled":
            prefs.water_enabled = state
            db.session.commit()
            flash(f"Water panel {'enabled' if state else 'disabled'}.", "success")
        elif field == "water_goal_liters":
            if value:
                try:
                    goal_value = float(value)
                except ValueError:
                    flash("Water goal must be a number.", "error")
                    return redirect(url_for("settings"))
                if goal_value <= 0:
                    flash("Water goal must be greater than zero.", "error")
                    return redirect(url_for("settings"))
                prefs.water_goal_liters = goal_value
            else:
                prefs.water_goal_liters = None
            db.session.commit()
            flash("Water goal updated.", "success")
        elif field == "background_key":
            if normalized not in {"trees", "mountain"}:
                flash("Invalid background choice.", "error")
                return redirect(url_for("settings"))
            prefs.background_key = normalized
            db.session.commit()
            flash("Background updated.", "success")

    return redirect(url_for("settings"))


@auth_bp.post("/settings/api")
@login_required
def settings_api() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    category = (payload.get("category") or "").strip().lower()
    field = (payload.get("field") or "").strip()
    value = payload.get("value")

    if not category or not field:
        return jsonify({"error": "Provide a category and field."}), 400

    try:
        if category == "feature":
            prefs = current_user.ensure_features()
            if field in {"mic_enabled", "tasks_enabled", "water_enabled"}:
                state = _coerce_bool(value)
                if state is None:
                    return jsonify({"error": "Invalid boolean value."}), 400
                setattr(prefs, field, state)
                db.session.commit()
                return jsonify({"status": "ok", "message": f"{field.replace('_', ' ').title()} set to {state}."})
            elif field == "water_goal_liters":
                goal = _coerce_float(value)
                if goal is not None and goal <= 0:
                    return jsonify({"error": "Goal must be greater than zero."}), 400
                prefs.water_goal_liters = goal
                db.session.commit()
                return jsonify({"status": "ok", "message": "Water goal updated."})
            elif field == "background_key":
                if not isinstance(value, str) or value.lower() not in {"trees", "mountain"}:
                    return jsonify({"error": "Invalid background value."}), 400
                prefs.background_key = value.lower()
                db.session.commit()
                return jsonify({"status": "ok", "message": "Background updated."})
            else:
                return jsonify({"error": f"Unsupported feature field '{field}'."}), 400
        elif category == "profile":
            profile = current_user.ensure_profile()
            if field in {"location", "occupation", "notes", "pronouns", "gender"}:
                setattr(profile, field, (value or "").strip())
            elif field == "age":
                if value in (None, ""):
                    profile.age = None
                else:
                    profile.age = int(value)
            elif field in {"height_cm", "weight_kg"}:
                if value in (None, ""):
                    setattr(profile, field, None)
                else:
                    setattr(profile, field, float(value))
            else:
                return jsonify({"error": f"Unsupported profile field '{field}'."}), 400
            db.session.commit()
            return jsonify({"status": "ok", "message": f"{field.replace('_', ' ').title()} updated."})
        else:
            return jsonify({"error": f"Unsupported category '{category}'."}), 400
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid value provided."}), 400


def _coerce_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return None


def _coerce_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, (float, int)):
        return float(value)
    if isinstance(value, str):
        normalized = value.replace(",", ".").strip()
        if not normalized:
            return None
        return float(normalized)
    return None
