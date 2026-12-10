from __future__ import annotations

import json
import random
import secrets
from typing import Any

import httpx

from app.core.config import settings

# Free OpenRouter models tried in order when the configured model is
# unavailable. Override the first choice with OPENROUTER_MODEL.
_FALLBACK_MODELS = [
    "meta/muse-ember-1.1:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
]


class AIQuestionError(RuntimeError):
    pass


def _models_to_try() -> list[str]:
    primary = (settings.openrouter_model or "").strip()
    models = [primary] if primary else []
    for model in _FALLBACK_MODELS:
        if model not in models:
            models.append(model)
    return models


def _extract_json(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _option_text(option: Any) -> str:
    if isinstance(option, dict):
        return str(option.get("text") or option.get("option") or "").strip()
    return str(option or "").strip()


def _validate_items(raw_items: Any, count: int) -> list[dict]:
    if isinstance(raw_items, dict):
        items = raw_items.get("questions") or []
    elif isinstance(raw_items, list):
        items = raw_items
    else:
        return []
    rng = random.Random(secrets.token_bytes(8))
    validated: list[dict] = []
    seen_texts: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        question_text = str(item.get("question") or item.get("question_text") or "").strip()
        raw_options = item.get("options") or []
        options = [_option_text(o) for o in raw_options]
        if len(question_text) < 10 or len(options) != 4:
            continue
        if len({o.casefold() for o in options}) != 4 or any(not o for o in options):
            continue
        if question_text.casefold() in seen_texts:
            continue
        # Resolve the correct answer text from letter / index / text forms.
        correct_text: str | None = None
        letter = str(item.get("correct_option") or "").strip().upper()
        if letter in {"A", "B", "C", "D"}:
            correct_text = options["ABCD".index(letter)]
        if correct_text is None:
            answer_text = str(item.get("correct_answer") or item.get("answer") or "").strip()
            for opt in options:
                if opt.casefold() == answer_text.casefold():
                    correct_text = opt
                    break
        if correct_text is None and isinstance(item.get("correct_index"), int):
            idx = item["correct_index"]
            if 0 <= idx < 4:
                correct_text = options[idx]
        if correct_text is None:
            # Model may have marked is_correct flags inside option dicts.
            for raw_opt, opt_text in zip(raw_options, options):
                if isinstance(raw_opt, dict) and raw_opt.get("is_correct"):
                    correct_text = opt_text
                    break
        if correct_text is None:
            continue
        wrongs = [o for o in options if o != correct_text]
        if len(wrongs) != 3:
            continue
        shuffled = [correct_text, *wrongs]
        rng.shuffle(shuffled)
        seen_texts.add(question_text.casefold())
        validated.append(
            {
                "question_text": question_text,
                "options": [
                    {"text": text, "is_correct": text == correct_text} for text in shuffled
                ],
            }
        )
        if len(validated) >= count:
            break
    return validated


def generate_questions(*, topic: str, count: int, difficulty: str, course_title: str) -> list[dict]:
    """Generate validated MCQs via a free OpenRouter model.

    Correct-answer positions are re-shuffled server-side per question, so
    stored options never favour position A. Raises AIQuestionError when the
    API key is not configured or every model fails.
    """
    api_key = (settings.openrouter_api_key or "").strip()
    if not api_key:
        raise AIQuestionError(
            "AI question generation is not configured on the server "
            "(OPENROUTER_API_KEY is not set)."
        )
    system = (
        "You are an experienced university examination setter. Reply with JSON only, "
        'exactly in this shape: {"questions":[{"question":"...","options":["...","...","...","..."],'
        '"correct_option":"A"}]}. Each question must have exactly 4 mutually exclusive options. '
        "Distribute correct_option evenly across A, B, C and D and shuffle option order."
    )
    user = (
        f"Course: {course_title}. Difficulty: {difficulty}. "
        f"Generate exactly {count} multiple-choice questions on the topic "
        f"\"{topic}\" suitable for a university CAT examination. "
        "Vary wording and scenarios; avoid duplicate or trick questions."
    )
    last_error: Exception | None = None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "MMUST CBT Question Generator",
    }
    for model in _models_to_try():
        try:
            with httpx.Client(timeout=150) as client:
                response = client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                        "temperature": 0.8,
                    },
                )
            if response.status_code != 200:
                last_error = AIQuestionError(
                    f"model {model} returned HTTP {response.status_code}"
                )
                continue
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
            items = _validate_items(_extract_json(content), count)
            if items:
                return items
            last_error = AIQuestionError(f"model {model} returned no valid questions")
        except Exception as exc:  # network, JSON shape, timeouts: try next model
            last_error = exc
            continue
    raise AIQuestionError(
        f"AI generation failed ({last_error}). Please try again in a few minutes."
    )
