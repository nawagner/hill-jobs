"""Extract salary from job description text using Meta Muse Ember via OpenRouter.

Used as a fallback when regex-based salary parsing finds nothing.
"""

import json
import logging
import os

import httpx

from app.ingest.salary_parser import ParsedSalary

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Meta Muse Ember. On
# Artificial Analysis (snapshot 2026-11-11) it scores 36.0 on the Intelligence
# Index to Claude Haiku 5.5's 36.5, at the same $0.10 / $0.50 per 1M tokens, but
# uses about a third of the tokens ($0.14 vs $0.41 per index task) and answers
# about twice as fast. No cheaper model on OpenRouter came within 3 points.
MODEL = "meta/muse-ember"

# Pulling a field out of a posting needs little thinking. The token limit covers
# that reasoning plus one short JSON object, so the answer isn't cut off.
REASONING = {"effort": "low", "exclude": True}
MAX_TOKENS = 1000


def json_schema_format(name: str, schema: dict) -> dict:
    """OpenRouter structured outputs: the reply must be JSON matching schema."""
    return {
        "type": "json_schema",
        "json_schema": {"name": name, "strict": True, "schema": schema},
    }


RESPONSE_FORMAT = json_schema_format(
    "salary",
    {
        "type": "object",
        "properties": {
            "min": {"type": ["number", "null"]},
            "max": {"type": ["number", "null"]},
            "period": {"anyOf": [{"type": "string", "enum": ["yearly", "hourly"]}, {"type": "null"}]},
        },
        "required": ["min", "max", "period"],
        "additionalProperties": False,
    },
)

SYSTEM_PROMPT = """\
Extract salary information from the following job posting text.
Return a JSON object with these fields:
- "min": minimum salary as a number (no dollar signs or commas), or null
- "max": maximum salary as a number (no dollar signs or commas), or null
- "period": "yearly" or "hourly", or null

If only one salary number is mentioned, use it for both min and max.
If no salary information is found, return {"min": null, "max": null, "period": null}.
Return ONLY the JSON object, no other text."""


def request_json(
    system_prompt: str,
    text: str,
    response_format: dict,
    api_key: str,
    what: str,
    *,
    model: str = MODEL,
    reasoning: dict = REASONING,
    max_tokens: int = MAX_TOKENS,
    temperature: float | None = 0,
    timeout: float = 30,
) -> dict | None:
    """Ask the model for one JSON object. Returns None on any failure.

    If OpenRouter rejects the JSON schema (HTTP 400), asks once more without it:
    the prompt asks for JSON too, so the fallback still works if a provider stops
    supporting structured outputs.
    """
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "response_format": response_format,
        "reasoning": reasoning,
        "max_tokens": max_tokens,
    }
    if temperature is not None:
        # The same listing should get the same answer on every run
        body["temperature"] = temperature
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        resp = httpx.post(OPENROUTER_URL, headers=headers, json=body, timeout=timeout)
        if resp.status_code == 400:
            logger.warning("OpenRouter rejected the %s request (%s); retrying without the JSON schema", what, resp.text[:200])
            body = {k: v for k, v in body.items() if k != "response_format"}
            resp = httpx.post(OPENROUTER_URL, headers=headers, json=body, timeout=timeout)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        logger.warning("OpenRouter %s call failed", what, exc_info=True)
        return None
    if not isinstance(content, str):
        # No answer: reasoning used up the tokens, or the model refused
        logger.warning("OpenRouter %s call returned no content", what)
        return None

    content = content.strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[1] if "\n" in content else content[3:]
        content = content.rsplit("```", 1)[0]
    try:
        data = json.loads(content.strip())
    except json.JSONDecodeError:
        logger.warning("Unparseable %s response: %s", what, content[:200])
        return None
    return data if isinstance(data, dict) else None


def extract_salary_with_llm(
    description_text: str,
    api_key: str | None = None,
) -> ParsedSalary | None:
    """Ask the model to extract salary from unstructured text.

    Returns ParsedSalary if the model finds salary info, None otherwise.
    """
    api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        logger.warning("OPENROUTER_API_KEY not set, skipping LLM salary extraction")
        return None

    # Truncate very long descriptions to save tokens
    text = description_text[:4000] if len(description_text) > 4000 else description_text

    data = request_json(SYSTEM_PROMPT, text, RESPONSE_FORMAT, api_key, "salary")
    if data is None:
        return None

    min_val = data.get("min")
    max_val = data.get("max")
    period = data.get("period")

    if min_val is None and max_val is None:
        return None

    # Normalize: if only one side is set, use it for both
    if min_val is not None and max_val is None:
        max_val = min_val
    elif max_val is not None and min_val is None:
        min_val = max_val

    try:
        min_val = float(min_val)
        max_val = float(max_val)
    except (TypeError, ValueError):
        logger.warning("LLM returned non-numeric salary values: %s", data)
        return None

    # Sanity checks
    if min_val <= 0 or max_val <= 0:
        return None
    if min_val > max_val:
        min_val, max_val = max_val, min_val

    if period not in ("yearly", "hourly"):
        # Infer from value
        period = "hourly" if min_val < 200 else "yearly"

    return ParsedSalary(min_value=min_val, max_value=max_val, period=period)
