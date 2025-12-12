from __future__ import annotations

import json
from typing import Any, Dict, List, TypedDict

import requests
from openai import OpenAI


class InsightPayload(TypedDict):
    mode: str  # one of: inspiration, question, suggestion
    content: str


class LlamaClient:
    """
    Thin wrapper over the AI provider (OpenAI Chat Completions or Ollama).

    This keeps networking concerns out of the Flask route so any host
    (Swift app, React Native, etc.) can call the same REST endpoint.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = 60,
        provider: str = "ollama",
        openai_api_key: str | None = None,
        openai_base_url: str = "https://api.openai.com/v1",
        openai_model: str = "gpt-4o-mini",
        openai_org: str | None = None,
        openai_project: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.provider = (provider or "ollama").lower()
        self.openai_model = openai_model
        self._openai_client = None
        if self.provider == "openai":
            self._openai_client = OpenAI(
                api_key=openai_api_key,
                base_url=openai_base_url,
                organization=openai_org,
                project=openai_project,
            )

    def chat(self, messages: List[Dict[str, str]]) -> str:
        if self.provider == "openai" and self._openai_client:
            completion = self._openai_client.chat.completions.create(
                model=self.openai_model,
                messages=messages,
                timeout=self.timeout,
            )
            return (completion.choices[0].message.content or "").strip()

        response = requests.post(
            f"{self.base_url}/api/chat",
            json={"model": self.model, "messages": messages, "stream": False},
            timeout=self.timeout,
        )

        if response.status_code == 404:
            return self._generate(messages)

        response.raise_for_status()
        return self._extract_message(response.json())

    def chat_with_model(self, override_model: str, messages: List[Dict[str, str]]) -> str:
        if self.provider == "openai" and self._openai_client:
            completion = self._openai_client.chat.completions.create(
                model=override_model,
                messages=messages,
                timeout=self.timeout,
            )
            return (completion.choices[0].message.content or "").strip()

        response = requests.post(
            f"{self.base_url}/api/chat",
            json={"model": override_model, "messages": messages, "stream": False},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return self._extract_message(response.json())

    def insights(self, journal_text: str) -> InsightPayload:
        system_prompt = (
            "You are Journal Buddy, a reflective companion speaking as if the entry describes a past event. "
            "Help the writer stay in a flow state by choosing whichever is most useful right now: "
            "a calming inspiration, a clarifying question, or a gentle suggestion that builds on what already happened. "
            "Keep it in the past-tense frame (e.g., 'When you faced...' / 'What might you take forward from that moment?'). "
            "Respond with STRICT JSON: {\"mode\":\"inspiration|question|suggestion\",\"content\":\"one sentence\"}. "
            "No markdown, no bullet lists, no extra commentary."
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    "Journal entry:\n"
                    f"{journal_text}\n\n"
                    'Return JSON only. Example: {"mode":"question","content":"What feeling keeps showing up here?"}'
                ),
            },
        ]

        raw_response = self.chat(messages)

        try:
            data = json.loads(raw_response)
            mode = str(data.get("mode", "")).strip().lower() or "inspiration"
            content = str(data.get("content", "")).strip()
            if not content:
                raise ValueError("Missing content")
            if mode not in {"inspiration", "question", "suggestion"}:
                mode = "inspiration"
            return InsightPayload(mode=mode, content=content)
        except json.JSONDecodeError:
            # Fallback: split into sentences and map heuristically.
            sentences = [part.strip() for part in raw_response.split(".") if part.strip()]
            content = sentences[0] + "." if sentences else raw_response
            return InsightPayload(mode="inspiration", content=content)
        except Exception:
            return InsightPayload(mode="inspiration", content=raw_response.strip() or "Take a breath and keep writing.")

    def mood_score(self, journal_text: str) -> float:
        """
        Returns a float between 0 (lowest mood) and 1 (brightest mood).
        """
        system_prompt = (
            "You analyze journal entries and assign a single mood score between 0 and 1, "
            "where 0 means deeply sad/low energy and 1 means joyful/optimistic. "
            "Consider tone, adjectives, and overall emotional arc. "
            "Respond with STRICT JSON: {\"score\": 0.0-1.0}. No commentary."
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Journal entry:\n{journal_text}\nReturn only JSON with the score field.",
            },
        ]
        raw_response = self.chat(messages)
        try:
            data = json.loads(raw_response)
            score = float(data.get("score", 0.5))
        except Exception:
            score = 0.5
        return max(0.0, min(score, 1.0))

    def _generate(self, messages: List[Dict[str, str]]) -> str:
        prompt = self._messages_to_prompt(messages)
        response = requests.post(
            f"{self.base_url}/api/generate",
            json={
                "model": self.model,
                "prompt": prompt,
                "stream": False,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return self._extract_message(response.json())

    def _extract_message(
        self, payload: Dict[str, Dict[str, str] | List[Dict[str, str]] | str]
    ) -> str:
        message = payload.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if content:
                return content

        if "response" in payload and isinstance(payload["response"], str):
            return payload["response"]

        if "output" in payload and isinstance(payload["output"], str):
            return payload["output"]

        if "messages" in payload and isinstance(payload["messages"], list):
            combined = " ".join(
                item.get("content", "") for item in payload["messages"] if isinstance(item, dict)
            ).strip()
            if combined:
                return combined

        if "responses" in payload and isinstance(payload["responses"], list):
            combined = " ".join(
                part for part in payload["responses"] if isinstance(part, str)
            ).strip()
            if combined:
                return combined

        return "No reply received from Llama model."

    @staticmethod
    def _messages_to_prompt(messages: List[Dict[str, str]]) -> str:
        lines = []
        for message in messages:
            role = message.get("role", "user").upper()
            content = message.get("content", "")
            lines.append(f"{role}: {content}")
        lines.append("ASSISTANT:")
        return "\n".join(lines).strip()

    def extract_profile_clues(self, journal_text: str) -> Dict[str, Any]:
        """
        Ask the model to infer key personal attributes from the journal entry.
        Expected JSON:
        {
            "location": "...",
            "gender": "...",
            "race": "...",
            "age": 29,
            "pronouns": "...",
            "occupation": "...",
            "confidence": 0-1
        }
        """
        system_prompt = (
            "You assist JournalJogAI by extracting personal profile hints from diary text. "
            "Only infer when the statement is explicit. When unsure, return an empty string."
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    "Journal entry:\n"
                    f"{journal_text}\n\n"
                    "Respond ONLY with JSON having keys: "
                    "location, race, age, gender, pronouns, occupation, confidence "
                    "(confidence is 0-1 float representing how certain you are overall). "
                    "Use numbers for age when possible; otherwise empty string."
                ),
            },
        ]

        raw = self.chat(messages)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}

        result: Dict[str, Dict[str, Any]] = {}
        default_conf = data.get("confidence", 0)
        for key in ["location", "race", "age", "gender", "pronouns", "occupation"]:
            value = data.get(key, "")
            confidence = data.get(f"{key}_confidence", default_conf)
            if isinstance(value, str):
                value = value.strip()
            if key == "age" and isinstance(value, str):
                stripped = value.strip()
                if stripped.isdigit():
                    value = int(stripped)
                elif stripped:
                    # keep as string if contains words
                    value = stripped

            result[key] = {"value": value, "confidence": confidence or 0}
        return result

    def summarize_journal(self, text: str) -> Dict[str, str]:
        messages = [
            {
                "role": "system",
                "content": (
                    "You analyze daily journal entries and craft a short, evocative title "
                    "(<=10 words) plus a concise summary (2-3 sentences)."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Journal entry for the day:\n"
                    f"{text}\n\n"
                    "Return JSON with keys 'title' and 'summary'. Keep it brief."
                ),
            },
        ]

        raw = self.chat(messages)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {"title": "Daily Reflection", "summary": "No summary available."}

        title = (data.get("title") or "Daily Reflection").strip()
        summary = (data.get("summary") or "No summary available.").strip()
        return {"title": title, "summary": summary}

    def polish_journal(self, text: str) -> str:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a careful editor who preserves the writer's tone while fixing grammar, spelling, and punctuation. "
                    "Do not add new ideas or commentary—only return the corrected journal entry text."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Clean up this journal entry. Keep the same perspective and meaning.\n"
                    f"{text}\n\n"
                    "Return only the polished entry."
                ),
            },
        ]

        polished = self.chat(messages).strip()
        return polished or text

    def extract_tasks(self, journal_text: str) -> List[Dict[str, str]]:
        """
        Extract actionable tasks/goals mentioned in the entry.
        Expected JSON array: [{"description": "...", "summary": "...", "due": "...", "confidence": 0-1}, ...]
        """
        messages = [
            {
                "role": "system",
                "content": (
                    "Identify future tasks/goals in the user's journal. "
                    "Only include items that clearly imply an action the writer plans to do. "
                    "Respond with JSON list of {description, summary, due, confidence}."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Journal entry:\n"
                    f"{journal_text}\n\n"
                    "Return JSON array only, e.g. "
                    "[{\"description\":\"Schedule dentist appointment\",\"summary\":\"Call Dr. Smith for May cleaning\",\"due\":\"May\"}]"
                ),
            },
        ]

        raw = self.chat(messages)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []

        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            return []

        tasks: List[Dict[str, str]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            description = (item.get("description") or "").strip()
            summary = (item.get("summary") or description[:140]).strip()
            due = (item.get("due") or "").strip()
            confidence = float(item.get("confidence") or 0)
            if not description:
                continue
            if len(summary) > 200:
                summary = summary[:197] + "…"
            tasks.append(
                {
                    "description": description,
                    "summary": summary or description,
                    "due": due,
                    "confidence": confidence,
                }
            )
        return tasks
