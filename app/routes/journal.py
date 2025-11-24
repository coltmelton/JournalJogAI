from __future__ import annotations

import string
from datetime import datetime, timedelta, date
import re
from typing import Any, Dict, Tuple, List

from flask import Blueprint, current_app, jsonify, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..models import JournalEntry, Task, WaterLog, UserProfile, MoodLog
from ..services import LlamaClient

journal_bp = Blueprint("journal", __name__, url_prefix="/journal")

TASK_KEYWORDS = {
    "call",
    "email",
    "schedule",
    "plan",
    "prepare",
    "finish",
    "complete",
    "send",
    "follow",
    "organize",
    "write",
    "draft",
    "submit",
    "meet",
    "check",
    "practice",
    "buy",
    "pay",
    "update",
    "review",
    "clean",
    "research",
    "set",
    "book",
    "design",
    "record",
    "study",
    "arrange",
    "confirm",
    "deliver",
    "fix",
    "collect",
    "install",
    "take",
    "get",
    "replace",
    "change",
    "pick",
    "order",
    "clean",
    "restock",
    "pack",
    "drop",
}

MAX_AUTO_TASKS = 4
WATER_INPUT_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]+)?")
WATER_UNIT_MAP: Dict[str, Tuple[str, float]] = {
    "l": ("L", 1.0),
    "liter": ("L", 1.0),
    "liters": ("L", 1.0),
    "ml": ("mL", 0.001),
    "milliliter": ("mL", 0.001),
    "milliliters": ("mL", 0.001),
    "millilitre": ("mL", 0.001),
    "millilitres": ("mL", 0.001),
    "litre": ("L", 1.0),
    "litres": ("L", 1.0),
    "oz": ("fl oz", 0.0295735),
    "ounce": ("fl oz", 0.0295735),
    "ounces": ("fl oz", 0.0295735),
    "cup": ("cups", 0.236588),
    "cups": ("cups", 0.236588),
    "glass": ("cups", 0.236588),
    "glasses": ("cups", 0.236588),
    "pt": ("pints", 0.473176),
    "pint": ("pints", 0.473176),
    "pints": ("pints", 0.473176),
    "gal": ("gal", 3.78541),
    "gallon": ("gal", 3.78541),
    "gallons": ("gal", 3.78541),
}
DEFAULT_WATER_GOAL_L = 2.3


def _is_plausible_task(description: str) -> bool:
    cleaned = " ".join(description.strip().split())
    if len(cleaned) < 6 or len(cleaned) > 160:
        return False
    if not any(ch.isalpha() for ch in cleaned):
        return False
    lowered = cleaned.lower()
    tokens = {
        token.strip(string.punctuation)
        for token in lowered.split()
        if token.strip(string.punctuation)
    }
    if tokens & TASK_KEYWORDS:
        return True
    trigger_phrases = (
        "need to",
        "need",
        "have to",
        "should",
        "must",
        "going to",
        "going to need",
        "plan to",
        "plan on",
        "out of",
        "ran out of",
        "i'm out of",
        "im out of",
        "gotta",
    )
    if any(phrase in lowered for phrase in trigger_phrases):
        return True
    if lowered.startswith(("i was", "i felt", "i am", "today i", "yesterday i")):
        return False
    return False


def _auto_title(content: str, entry_date: datetime.date) -> str:
    snippet = " ".join(content.strip().split())
    if snippet:
        return (snippet[:60] + "…") if len(snippet) > 60 else snippet
    return entry_date.strftime("Entry - %b %d, %Y")


def _fallback_summary(text: str) -> str:
    snippet = " ".join(text.strip().split())
    if not snippet:
        return "Summary unavailable."
    return (snippet[:240] + "…") if len(snippet) > 240 else snippet



def _normalize_unit(unit: str | None) -> tuple[str, float]:
    if not unit:
        return WATER_UNIT_MAP["l"]
    normalized = unit.lower().strip()
    if normalized in WATER_UNIT_MAP:
        return WATER_UNIT_MAP[normalized]
    if normalized.endswith("s") and normalized[:-1] in WATER_UNIT_MAP:
        return WATER_UNIT_MAP[normalized[:-1]]
    return WATER_UNIT_MAP["l"]


def _parse_water_payload(payload: Dict[str, Any]) -> tuple[float, str, float, str]:
    raw_value = (payload.get("raw_value") or payload.get("value") or "").strip()
    amount = payload.get("amount")
    unit = (payload.get("unit") or "").strip()

    parsed_amount: float | None = None
    parsed_unit: str | None = unit or None

    if amount not in (None, ""):
        try:
            parsed_amount = float(amount)
        except (ValueError, TypeError):
            raise ValueError("Amount must be a number.")
    elif raw_value:
        match = WATER_INPUT_RE.match(raw_value.lower())
        if not match:
            raise ValueError("Enter a number like '12 oz' or '0.5 L'.")
        parsed_amount = float(match.group(1))
        parsed_unit = match.group(2) or parsed_unit
    else:
        raise ValueError("Provide an amount to log.")

    if not parsed_amount or parsed_amount <= 0:
        raise ValueError("Amount must be greater than zero.")

    unit_label, multiplier = _normalize_unit(parsed_unit)
    liters = parsed_amount * multiplier
    if liters <= 0:
        raise ValueError("Unable to convert that amount.")

    display_text = raw_value or f"{parsed_amount:g} {unit_label}"
    return liters, unit_label, parsed_amount, display_text


def _fallback_mood_score(text: str) -> float:
    lowered = text.lower()
    positive = sum(1 for word in ("grateful", "hope", "excited", "happy", "joy", "love") if word in lowered)
    negative = sum(1 for word in ("sad", "tired", "angry", "anxious", "worried", "lonely") if word in lowered)
    total = positive + negative
    if total == 0:
        return 0.5
    return max(0.0, min(1.0, (positive / total)))


def _estimate_mood_score(entry_text: str) -> float:
    cleaned = (entry_text or "").strip()
    if not cleaned:
        return 0.5
    client: LlamaClient = current_app.config["LLAMA_CLIENT"]
    try:
        return client.mood_score(cleaned)
    except Exception:
        return _fallback_mood_score(cleaned)


def _hydration_goal_liters(profile: UserProfile | None, custom_goal: float | None = None) -> float:
    if custom_goal and custom_goal > 0:
        return max(0.25, min(custom_goal, 8.0))
    goal = DEFAULT_WATER_GOAL_L
    if not profile:
        return goal

    weight = profile.weight_kg or 0
    height = profile.height_cm or 0

    if weight > 0:
        goal = max(goal, weight * 0.033)
    if height > 0:
        goal += max(height - 165, 0) * 0.002

    return max(1.5, min(goal, 5.5))


def _format_liters(value: float) -> str:
    if value >= 1:
        return f"{value:.2f} L".rstrip('0').rstrip('.')
    return f"{value * 1000:.0f} mL"

def _update_profile_from_entry(entry: JournalEntry, client: LlamaClient) -> None:
    clues = client.extract_profile_clues(entry.content)
    if not clues:
        return
    profile = current_user.ensure_profile()
    updated = False
    for key, payload in clues.items():
        if not isinstance(payload, dict):
            continue
        value = payload.get("value")
        confidence = payload.get("confidence") or 0
        if isinstance(value, str):
            value = value.strip()
        if not value and value != 0:
            continue
        if key == "age":
            if isinstance(value, str):
                if value.isdigit():
                    value = int(value)
                else:
                    continue
        elif key in {"height_cm", "weight_kg"}:
            if isinstance(value, str):
                match = re.search(r"[0-9]+(?:\.[0-9]+)?", value)
                if not match:
                    continue
                value = float(match.group(0))
            else:
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    continue
            if key == "height_cm" and not 80 <= value <= 250:
                continue
            if key == "weight_kg" and not 30 <= value <= 300:
                continue
        if confidence < 0.4 and getattr(profile, key, None):
            continue
        setattr(profile, key, value)
        updated = True

    if updated:
        profile.updated_from_journal = True
        db.session.commit()


def _update_tasks_from_entry(entry: JournalEntry, client: LlamaClient) -> None:
    tasks = client.extract_tasks(entry.content)
    if not tasks:
        return
    updated = False
    added = 0
    for task in tasks:
        desc = (task.get("description") or "").strip()
        summary = (task.get("summary") or desc[:120]).strip()
        due = (task.get("due") or "").strip()
        confidence = float(task.get("confidence") or 0)
        if not desc or not _is_plausible_task(desc):
            continue
        if confidence < 0.4:
            continue
        existing = Task.query.filter_by(
            user_id=current_user.id, description=desc, is_completed=False
        ).first()
        if existing:
            continue
        db.session.add(
            Task(
                user_id=current_user.id,
                description=desc,
                summary=summary or desc,
                due_date=due,
            )
        )
        updated = True
        added += 1
        if added >= MAX_AUTO_TASKS:
            break
    if updated:
        db.session.commit()


def _water_status_payload() -> Dict[str, Any]:
    today = datetime.utcnow().date()
    prefs = current_user.feature_settings
    custom_goal = None
    if prefs and prefs.water_goal_liters and prefs.water_goal_liters > 0:
        custom_goal = prefs.water_goal_liters
    logs = (
        WaterLog.query.filter_by(user_id=current_user.id, entry_date=today)
        .order_by(WaterLog.created_at.desc())
        .all()
    )
    total = sum(log.amount_liters for log in logs)
    profile = current_user.profile
    goal = _hydration_goal_liters(profile, custom_goal)
    percent = round((total / goal) * 100, 1) if goal else 0.0
    remaining = max(goal - total, 0.0)
    if custom_goal:
        goal_hint = "Using your custom hydration goal."
    elif profile and (profile.height_cm or profile.weight_kg):
        goal_hint = "Goal tuned to your height & weight."
    else:
        goal_hint = "Using the general hydration recommendation."

    return {
        "date": today.isoformat(),
        "human_date": today.strftime("%b %d"),
        "goal_liters": goal,
        "goal_display": _format_liters(goal),
        "goal_hint": goal_hint,
        "total_liters": total,
        "total_display": _format_liters(total),
        "percent": percent,
        "progress_percent": min(percent, 150.0),
        "remaining_liters": remaining,
        "remaining_display": _format_liters(remaining),
        "entries": [
            {
                "id": log.id,
                "display": log.original_text or f"{log.original_amount:g} {log.original_unit}",
                "liters": log.amount_liters,
                "recorded_at": log.created_at.isoformat(),
            }
            for log in logs
        ],
    }


@journal_bp.post("/save")
@login_required
def save_entry() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    raw_content = (payload.get("content") or "").strip()
    if not raw_content:
        return jsonify({"error": "Nothing to save."}), 400

    timestamp_str = payload.get("timestamp")
    try:
        timestamp = datetime.fromisoformat(timestamp_str) if timestamp_str else datetime.utcnow()
    except ValueError:
        timestamp = datetime.utcnow()

    entry_date = timestamp.date()
    target_date_str = (payload.get("target_date") or "").strip()
    if target_date_str:
        try:
            custom_date = date.fromisoformat(target_date_str)
        except ValueError:
            return jsonify({"error": "Please choose a valid date."}), 400
        if custom_date > datetime.utcnow().date():
            return jsonify({"error": "Future dates are not allowed."}), 400
        entry_date = custom_date
    time_stamp = timestamp.strftime("%I:%M %p").lstrip("0")

    entry = JournalEntry.query.filter_by(user_id=current_user.id, entry_date=entry_date).first()
    if entry:
        entry.content = f"{entry.content.strip()}\n\n--- {time_stamp} ---\n{raw_content.strip()}"
        entry.updated_at = datetime.utcnow()
        entry.title = _auto_title(entry.content, entry_date)
    else:
        entry = JournalEntry(
            user_id=current_user.id,
            entry_date=entry_date,
            title=_auto_title(raw_content, entry_date),
            content=f"--- {time_stamp} ---\n{raw_content.strip()}",
            summary="",
        )
        db.session.add(entry)

    entry.summary = ""
    client: LlamaClient = current_app.config["LLAMA_CLIENT"]
    _update_profile_from_entry(entry, client)
    _update_tasks_from_entry(entry, client)

    db.session.flush()
    mood_score = _estimate_mood_score(raw_content)
    mood_log = MoodLog(
        user_id=current_user.id,
        entry_id=entry.id,
        entry_date=entry_date,
        score=mood_score,
    )
    db.session.add(mood_log)

    db.session.commit()
    return jsonify({"message": "Saved", "redirect": url_for("journal.list_entries")})


@journal_bp.get("/entries")
@login_required
def list_entries() -> Any:
    feature_prefs = current_user.ensure_features()
    entries = (
        JournalEntry.query.filter_by(user_id=current_user.id)
        .order_by(JournalEntry.entry_date.desc())
        .all()
    )
    return render_template(
        "journal_entries.html",
        entries=entries,
        active_page="journal_entries",
        feature_prefs=feature_prefs,
    )


@journal_bp.get("/summary/<int:entry_id>")
@login_required
def fetch_summary(entry_id: int) -> Any:
    entry = JournalEntry.query.filter_by(id=entry_id, user_id=current_user.id).first_or_404()
    refresh = (request.args.get("refresh") or "").lower() in {"1", "true", "yes", "refresh"}
    if refresh or not entry.summary:
        llama_client: LlamaClient = current_app.config["LLAMA_CLIENT"]
        summary = ""
        new_title = ""
        try:
            data = llama_client.summarize_journal(entry.content)
            summary = (data.get("summary") or "").strip()
            new_title = (data.get("title") or "").strip()
        except Exception:
            current_app.logger.exception("Summary request failed for entry %s", entry_id)
            summary = ""
            new_title = ""

        if not summary:
            summary = _fallback_summary(entry.content)
        entry.summary = summary
        if new_title:
            entry.title = new_title
        elif not entry.title:
            entry.title = _auto_title(entry.content, entry.entry_date)
        db.session.commit()
    return jsonify({"summary": entry.summary or _fallback_summary(entry.content), "title": entry.title})


@journal_bp.post("/entries/<int:entry_id>/polish")
@login_required
def polish_entry(entry_id: int) -> Any:
    entry = JournalEntry.query.filter_by(id=entry_id, user_id=current_user.id).first_or_404()
    llama_client: LlamaClient = current_app.config["LLAMA_CLIENT"]
    try:
        polished = llama_client.polish_journal(entry.content).strip()
    except Exception as exc:
        current_app.logger.exception("Polish request failed.")
        return jsonify({"error": "Unable to polish entry right now."}), 502

    if not polished:
        return jsonify({"error": "Polished text was empty."}), 500

    entry.content = polished
    entry.summary = ""
    if not entry.title:
        entry.title = _auto_title(entry.content, entry.entry_date)
    db.session.commit()
    return jsonify({"content": entry.content})


@journal_bp.get("/tasks")
@login_required
def list_tasks() -> Any:
    tasks = (
        Task.query.filter_by(user_id=current_user.id, is_completed=False)
        .order_by(Task.created_at.asc())
        .all()
    )
    return jsonify(
        [
            {
                "id": task.id,
                "description": task.description,
                "summary": task.summary,
                "due": task.due_date,
            }
            for task in tasks
        ]
    )


@journal_bp.post("/tasks")
@login_required
def add_task() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    description = (payload.get("description") or "").strip()
    if not description:
        return jsonify({"error": "Task description required."}), 400
    summary = (payload.get("summary") or description[:140]).strip()
    due = (payload.get("due") or "").strip()

    task = Task(
        user_id=current_user.id,
        description=description,
        summary=summary or description,
        due_date=due,
    )
    db.session.add(task)
    db.session.commit()
    return jsonify({"message": "Task added.", "task": {"id": task.id}})


@journal_bp.post("/tasks/<int:task_id>/complete")
@login_required
def complete_task(task_id: int) -> Any:
    task = Task.query.filter_by(id=task_id, user_id=current_user.id, is_completed=False).first_or_404()
    task.is_completed = True
    db.session.commit()
    return jsonify({"message": "Task completed."})


@journal_bp.get("/water")
@login_required
def get_water_today() -> Any:
    return jsonify(_water_status_payload())


@journal_bp.post("/water")
@login_required
def add_water_entry() -> Any:
    payload: Dict[str, Any] = request.get_json(silent=True) or {}
    try:
        liters, unit_label, original_amount, display_text = _parse_water_payload(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    today = datetime.utcnow().date()
    log = WaterLog(
        user_id=current_user.id,
        entry_date=today,
        amount_liters=liters,
        original_amount=original_amount,
        original_unit=unit_label,
        original_text=display_text,
    )
    db.session.add(log)
    db.session.commit()
    return jsonify(_water_status_payload())


@journal_bp.delete("/water/<int:log_id>")
@login_required
def delete_water_entry(log_id: int) -> Any:
    log = WaterLog.query.filter_by(id=log_id, user_id=current_user.id).first_or_404()
    db.session.delete(log)
    db.session.commit()
    return jsonify(_water_status_payload())


@journal_bp.get("/water/analytics")
@login_required
def water_analytics() -> Any:
    mode = (request.args.get("mode") or "day").lower()
    if mode not in {"day", "week"}:
        return jsonify({"error": "Mode must be 'day' or 'week'."}), 400
    date_str = request.args.get("date")
    today = datetime.utcnow().date()
    if date_str:
        try:
            target_date = datetime.fromisoformat(date_str).date()
        except ValueError:
            return jsonify({"error": "Invalid date."}), 400
    else:
        target_date = today
    if target_date > today or target_date < today - timedelta(days=30):
        return jsonify({"error": "Date must be within the last 30 days."}), 400

    feature_prefs = current_user.feature_settings
    custom_goal = None
    if feature_prefs and feature_prefs.water_goal_liters and feature_prefs.water_goal_liters > 0:
        custom_goal = feature_prefs.water_goal_liters
    profile = current_user.profile
    goal = _hydration_goal_liters(profile, custom_goal)
    if goal <= 0:
        goal = DEFAULT_WATER_GOAL_L

    points: List[Dict[str, Any]] = []
    total_logged = 0.0

    if mode == "day":
        logs = (
            WaterLog.query.filter_by(user_id=current_user.id, entry_date=target_date)
            .order_by(WaterLog.created_at.asc())
            .all()
        )
        cumulative = 0.0
        for log in logs:
            cumulative += log.amount_liters
            total_logged = cumulative
            percent = 0.0 if goal <= 0 else min((cumulative / goal) * 100, 200)
            label_time = log.created_at.strftime("%I:%M %p").lstrip("0")
            points.append(
                {
                    "label": label_time or log.created_at.strftime("%H:%M"),
                    "value": round(percent, 2),
                }
            )
    else:
        start_date = target_date - timedelta(days=6)
        logs = (
            WaterLog.query.filter(
                WaterLog.user_id == current_user.id,
                WaterLog.entry_date >= start_date,
                WaterLog.entry_date <= target_date,
            )
            .all()
        )
        daily_totals: Dict[datetime.date, float] = {}
        for log in logs:
            daily_totals.setdefault(log.entry_date, 0.0)
            daily_totals[log.entry_date] += log.amount_liters
        points = []
        for i in range(7):
            date_key = start_date + timedelta(days=i)
            label = date_key.strftime("%a %d")
            day_total = daily_totals.get(date_key, 0.0)
            total_logged += day_total
            percent = 0.0 if goal <= 0 else min((day_total / goal) * 100, 200)
            points.append({"label": label, "value": round(percent, 2)})

    remaining_liters = None
    remaining_display = "—"
    if mode == "day":
        remaining_liters = max(goal - total_logged, 0.0)
        remaining_display = _format_liters(remaining_liters)

    return jsonify(
        {
            "mode": mode,
            "points": points,
            "goal_liters": goal,
            "goal_display": _format_liters(goal),
            "total_liters": total_logged,
            "total_display": _format_liters(total_logged),
            "remaining_liters": remaining_liters,
            "remaining_display": remaining_display,
        }
    )


@journal_bp.get("/mood/analytics")
@login_required
def mood_analytics() -> Any:
    mode = (request.args.get("mode") or "day").lower()
    if mode not in {"day", "week"}:
        return jsonify({"error": "Mode must be 'day' or 'week'."}), 400
    date_str = request.args.get("date")
    today = datetime.utcnow().date()
    if date_str:
        try:
            target_date = datetime.fromisoformat(date_str).date()
        except ValueError:
            return jsonify({"error": "Invalid date."}), 400
    else:
        target_date = today
    if target_date > today or target_date < today - timedelta(days=30):
        return jsonify({"error": "Date must be within the last 30 days."}), 400

    points: List[Dict[str, Any]] = []
    scores: List[float] = []

    if mode == "day":
        logs = (
            MoodLog.query.filter_by(user_id=current_user.id, entry_date=target_date)
            .order_by(MoodLog.recorded_at.asc())
            .all()
        )
        for log in logs:
            pct = round(log.score * 100, 2)
            scores.append(log.score)
            label = log.recorded_at.strftime("%I:%M %p").lstrip("0")
            points.append({"label": label or log.recorded_at.strftime("%H:%M"), "value": pct})
    else:
        start_date = target_date - timedelta(days=6)
        logs = (
            MoodLog.query.filter(
                MoodLog.user_id == current_user.id,
                MoodLog.entry_date >= start_date,
                MoodLog.entry_date <= target_date,
            )
            .all()
        )
        daily_scores: Dict[date, List[float]] = {}
        for log in logs:
            daily_scores.setdefault(log.entry_date, []).append(log.score)
            scores.append(log.score)
        for i in range(7):
            date_key = start_date + timedelta(days=i)
            day_scores = daily_scores.get(date_key, [])
            avg = sum(day_scores) / len(day_scores) if day_scores else None
            pct = round((avg or 0.0) * 100, 2) if avg is not None else None
            label = date_key.strftime("%a %d")
            points.append({"label": label, "value": pct})

    average_percent = round((sum(scores) / len(scores)) * 100, 2) if scores else None

    return jsonify(
        {
            "mode": mode,
            "points": points,
            "average_percent": average_percent,
        }
    )


def _compute_streak(dates: set[date]) -> dict[str, Any]:
    today = datetime.utcnow().date()
    if not dates:
        return {"streak": 0, "has_today": False, "last_date": None}

    has_today = today in dates
    start_day = today if has_today else today - timedelta(days=1)
    if start_day not in dates:
        return {"streak": 0, "has_today": has_today, "last_date": max(dates)}

    streak = 0
    cursor = start_day
    while cursor in dates:
        streak += 1
        cursor -= timedelta(days=1)

    return {"streak": streak, "has_today": has_today, "last_date": max(dates)}


@journal_bp.get("/streak")
@login_required
def streak() -> Any:
    """Return current journal streak."""
    entry_dates = {
        row[0]
        for row in db.session.query(JournalEntry.entry_date)
        .filter(JournalEntry.user_id == current_user.id)
        .all()
    }

    journal_streak = _compute_streak(entry_dates)

    return jsonify({"streak": journal_streak})


@journal_bp.get("/brainstorm")
@login_required
def brainstorm_prompt() -> Any:
    """Return a single short journaling prompt from Llama."""
    llama_client: LlamaClient = current_app.config["LLAMA_CLIENT"]
    system_prompt = (
        "You generate concise, creative journaling prompts. "
        "Keep it under 16 words, no numbering, no quotes, no emojis."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "Give one fresh journaling prompt now."},
    ]
    try:
        prompt = llama_client.chat(messages).strip()
    except Exception:
        prompt = ""
    if not prompt:
        prompt = "Notice one moment today that shifted your mood—why did it land that way?"
    return jsonify({"prompt": prompt})


@journal_bp.get("/consistency")
@login_required
def consistency_heatmap() -> Any:
    """
    Return a GitHub-style streak dataset for journal entries or water logs (last 365 days).
    """
    series = (request.args.get("series") or "journal").lower()
    if series not in {"journal", "water"}:
        return jsonify({"error": "Series must be 'journal' or 'water'."}), 400

    today = datetime.utcnow().date()
    start_date = today - timedelta(days=364)

    if series == "journal":
        rows = (
            db.session.query(JournalEntry.entry_date, db.func.count(JournalEntry.id))
            .filter(
                JournalEntry.user_id == current_user.id,
                JournalEntry.entry_date >= start_date,
                JournalEntry.entry_date <= today,
            )
            .group_by(JournalEntry.entry_date)
            .all()
        )
    else:
        rows = (
            db.session.query(WaterLog.entry_date, db.func.count(WaterLog.id))
            .filter(
                WaterLog.user_id == current_user.id,
                WaterLog.entry_date >= start_date,
                WaterLog.entry_date <= today,
            )
            .group_by(WaterLog.entry_date)
            .all()
        )

    counts = {entry_date: count for entry_date, count in rows}
    days = []
    max_count = 0
    for i in range(98):
        day = start_date + timedelta(days=i)
        count = int(counts.get(day, 0))
        max_count = max(max_count, count)
        days.append({"date": day.isoformat(), "count": count})

    return jsonify({"series": series, "days": days, "max_count": max_count})
