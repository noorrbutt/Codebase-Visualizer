from __future__ import annotations

import asyncio
import json
import re
from typing import Dict, List

from groq import Groq
from redis import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.exceptions import AIBudgetExceededError, AIServiceError, AIMalformedResponseError
from app.logging import get_logger
from app.services.redis_client import get_redis_client

logger = get_logger(__name__)

GROQ_MODEL = "openai/gpt-oss-120b"

_AI_BUDGET_SCRIPT = """
for i = 1, 4 do
    local count = tonumber(redis.call("GET", KEYS[i])) or 0
    local limit = tonumber(ARGV[i])
    if count >= limit then
        return i
    end
end

for i = 1, 4 do
    redis.call("INCR", KEYS[i])
    if redis.call("TTL", KEYS[i]) == -1 then
        redis.call("EXPIRE", KEYS[i], tonumber(ARGV[i + 4]))
    end
end

return 0
"""

_AI_BUDGET_REFUND_SCRIPT = """
for i = 1, 4 do
    local count = tonumber(redis.call("GET", KEYS[i])) or 0
    if count > 0 then
        redis.call("DECR", KEYS[i])
    end
end

return 0
"""


def _truncate_at_sentence_end(text: str, max_chars: int = 600) -> str:
    if len(text) <= max_chars:
        return text

    candidate = text[:max_chars]
    sentence_ends = list(re.finditer(r"""[.!?](?:["')\]]*)?(?=\s|$)""", candidate))
    if not sentence_ends:
        return ""
    return candidate[:sentence_ends[-1].end()].rstrip()


class AIService:
    def __init__(
        self,
        hourly_limit: int | None = None,
        daily_limit: int | None = None,
        client_hourly_limit: int | None = None,
        client_daily_limit: int | None = None,
        redis_client: Redis | None = None,
    ) -> None:
        self.client = Groq(api_key=settings.GROQ_API_KEY) if settings.GROQ_API_KEY else None
        self.hourly_limit = hourly_limit if hourly_limit is not None else settings.AI_MAX_REQUESTS_PER_HOUR
        self.daily_limit = daily_limit if daily_limit is not None else settings.AI_MAX_REQUESTS_PER_DAY
        self.client_hourly_limit = (
            client_hourly_limit if client_hourly_limit is not None else settings.AI_MAX_CLIENT_REQUESTS_PER_HOUR
        )
        self.client_daily_limit = (
            client_daily_limit if client_daily_limit is not None else settings.AI_MAX_CLIENT_REQUESTS_PER_DAY
        )
        self.auto_hourly_limit = settings.AI_AUTO_HOURLY_LIMIT
        self.auto_daily_limit = settings.AI_AUTO_DAILY_LIMIT
        self.summary_reserved_hourly = settings.AI_SUMMARY_RESERVED_HOURLY
        self._redis_client = redis_client

    def _get_redis_client(self) -> Redis:
        return self._redis_client or get_redis_client()

    @staticmethod
    def _redis_budget_fail_open() -> bool:
        return settings.APP_ENV != "production" and not settings.REDIS_REQUIRED

    def ensure_budget_available(
        self, client_ip: str | None = None, *, is_summary: bool = False
    ) -> None:
        client_identifier = client_ip or "unknown"
        is_system_client = bool(client_ip and client_ip.startswith("system:"))
        client_hourly_limit = (
            self.auto_hourly_limit if is_system_client else self.client_hourly_limit
        )
        client_daily_limit = (
            self.auto_daily_limit if is_system_client else self.client_daily_limit
        )

        hourly_key = "ai_budget:hourly"
        daily_key = "ai_budget:daily"
        client_hourly_key = f"ai_budget:hourly:{client_identifier}"
        client_daily_key = f"ai_budget:daily:{client_identifier}"
        global_hourly_limit = (
            self.hourly_limit
            if is_summary
            else max(0, self.hourly_limit - self.summary_reserved_hourly)
        )

        counters = (
            (
                hourly_key,
                3600,
                global_hourly_limit,
                "AI hourly budget exceeded for client {}: global_hourly={} limit={}",
                "AI request hourly budget exceeded",
            ),
            (
                daily_key,
                86400,
                self.daily_limit,
                "AI daily budget exceeded for client {}: global_daily={} limit={}",
                "AI request daily budget exceeded",
            ),
            (
                client_hourly_key,
                3600,
                client_hourly_limit,
                "AI hourly client budget exceeded for client {}: client_hourly={} limit={}",
                "AI request hourly client budget exceeded",
            ),
            (
                client_daily_key,
                86400,
                client_daily_limit,
                "AI daily client budget exceeded for client {}: client_daily={} limit={}",
                "AI request daily client budget exceeded",
            ),
        )
        try:
            redis_client = self._get_redis_client()
            reserve_budget = redis_client.register_script(_AI_BUDGET_SCRIPT)
            failed_index = int(
                reserve_budget(
                    keys=[key for key, _, _, _, _ in counters],
                    args=[
                        *(limit for _, _, limit, _, _ in counters),
                        *(ttl for _, ttl, _, _, _ in counters),
                    ],
                )
            )
            if failed_index:
                key, _, limit, log_message, error_message = counters[failed_index - 1]
                count = int(redis_client.get(key) or 0) + 1
                logger.warning(log_message, client_identifier, count, limit)
                raise AIBudgetExceededError(error_message)
        except RedisError as exc:
            if self._redis_budget_fail_open():
                logger.warning("Redis unavailable; skipping AI budget enforcement in non-production")
                return
            raise AIServiceError("AI budget unavailable") from exc

    def refund_budget(self, client_ip: str | None = None) -> None:
        client_identifier = client_ip or "unknown"
        keys = [
            "ai_budget:hourly",
            "ai_budget:daily",
            f"ai_budget:hourly:{client_identifier}",
            f"ai_budget:daily:{client_identifier}",
        ]
        try:
            refund_budget = self._get_redis_client().register_script(
                _AI_BUDGET_REFUND_SCRIPT
            )
            refund_budget(keys=keys, args=[])
        except RedisError:
            logger.warning("Redis unavailable; unable to refund AI budget")

    def generate_repo_summary(
        self,
        repo_name: str,
        file_list: List[str],
        client_ip: str | None = None,
        readme_excerpt: str | None = None,
        manifest_excerpt: str | None = None,
        top_files: List[str] | None = None,
    ) -> str:
        if not self.client:
            raise AIServiceError("GROQ_API_KEY not configured")

        self.ensure_budget_available(client_ip=client_ip, is_summary=True)

        context = [
            f"Repository: {repo_name}",
            f"Files: {', '.join(file_list[:50])}",
            f"Most depended-on files: {', '.join(top_files or [])}",
        ]
        if readme_excerpt:
            context.append(f"Root README excerpt:\n{readme_excerpt[:1500]}")
        if manifest_excerpt:
            context.append(f"Project manifest excerpt:\n{manifest_excerpt}")
        repository_context = "\n".join(context)

        prompt = (
            "Write a 2-3 sentence plain-English summary as a senior developer explaining this repository to a teammate. "
            "Cover what the project does, its main technologies or frameworks, and its core modules or areas of responsibility. "
            "Use the supplied README and manifest excerpts when available, together with the file structure and most depended-on files. "
            "Keep the summary factual and no longer than 80 words. "
            f"Repository context:\n{repository_context}\n"
            'Return ONLY a JSON object with exactly one key, "summary", containing that text. '
            "Return nothing else — no markdown, no explanation, just the JSON object."
        )

        logger.info("Sending repo summary prompt to Groq for {}", repo_name)
        try:
            response = self.client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                # GROQ_MODEL is a reasoning model: without a forced response_format
                # it can leave `content` empty and put its scratchpad reasoning in a
                # separate `reasoning` field instead. Forcing json_object here mirrors
                # _call_analyze_file, which reliably gets a clean answer in `content`.
                response_format={"type": "json_object"},
                # 200 was too tight — the model spends part of the budget on internal
                # reasoning before it ever emits JSON, so content came back empty and
                # Groq returned json_validate_failed with no failed_generation at all.
                # 900 matches _call_analyze_file, which works reliably.
                max_tokens=900,
                temperature=0.7,
            )
            raw_text = (response.choices[0].message.content or "").strip()
            usage = getattr(response, "usage", None)
            if usage is not None:
                logger.info("AI repo summary usage: {}", usage)

            if not raw_text:
                raise AIServiceError("Groq returned an empty repo summary")

            try:
                parsed = json.loads(raw_text)
                summary = str(parsed["summary"]).strip()
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise AIMalformedResponseError("invalid_summary_json: " + raw_text[:120]) from exc

            if not summary:
                raise AIServiceError("Groq returned an empty repo summary")

            return summary
        except AIBudgetExceededError:
            raise
        except AIServiceError:
            self.refund_budget(client_ip)
            raise

        except Exception as exc:
            self.refund_budget(client_ip)
            raise AIServiceError(str(exc)) from exc

    def _call_analyze_file(self, file_path: str, snippet: str) -> Dict[str, str]:
        response = self.client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": (
                "Analyze the following source file and return ONLY a JSON object with exactly these keys: "
                "summary, summary_detail, complexity, role. "
                "summary: 2 sentences, plain-English, what this file does. "
                "summary_detail: exactly 3 sentences, no more, covering key functions/classes, how this file connects to other parts of the codebase, and any notable complexity or design choices. "
                "complexity: one of low/medium/high. "
                "role: one of entry_point/api_router/data_model/service/utility/config/test/static/unknown. "
                "Return nothing else — no markdown, no explanation, just the JSON object. "
                f"File: {file_path}. Content:\n{snippet}"
            )}],
            response_format={"type": "json_object"},
            max_tokens=900,
            temperature=0.3,
        )
        raw_text = response.choices[0].message.content.strip()
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info("AI file analysis usage: {}", usage)

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise AIMalformedResponseError("invalid_json: " + raw_text[:120]) from exc

        if not all(key in parsed for key in ("summary", "summary_detail", "complexity", "role")):
            raise AIMalformedResponseError("missing_keys: " + str(list(parsed.keys())))

        complexity = str(parsed["complexity"]).strip().lower()
        if complexity not in {"low", "medium", "high"}:
            complexity = "medium"

        role = str(parsed["role"]).strip().lower().replace(" ", "_").replace("-", "_")
        if role not in {
            "entry_point",
            "api_router",
            "data_model",
            "service",
            "utility",
            "config",
            "test",
            "static",
            "unknown",
        }:
            role = "unknown"

        return {
            "summary": _truncate_at_sentence_end(str(parsed["summary"]).strip()),
            "summary_detail": _truncate_at_sentence_end(
                str(parsed["summary_detail"]).strip()
            ),
            "complexity": complexity,
            "role": role,
        }

    @staticmethod
    def _is_retryable_rate_limit_error(exc: Exception) -> bool:
        if exc.__class__.__name__ == "RateLimitError":
            return True

        if getattr(exc, "status_code", None) == 429:
            return True

        response = getattr(exc, "response", None)
        if getattr(response, "status_code", None) == 429:
            return True

        return False

    def _is_json_validate_error(self, exc: Exception) -> bool:
        # Do not treat AIMalformedResponseError as automatically retryable.
        # Some malformed responses are non-retryable (model produced garbage),
        # while others may come from the provider indicating a transient validation
        # failure. We keep the original string/body checks below to detect the
        # latter cases.

        # Some Groq errors surface as exceptions with a `body` attribute
        # containing {'error': {'code': 'json_validate_failed'}}. Others
        # may include the code in the text message. Treat these as
        # retryable so a truncated JSON can be retried.
        body = getattr(exc, "body", None)
        if isinstance(body, dict):
            code = body.get("error", {}).get("code")
            if code == "json_validate_failed":
                return True

        msg = str(exc)
        if "json_validate_failed" in msg or "json_validate" in msg:
            return True

        return False

    async def analyze_file(
        self,
        file_path: str,
        content: str,
        timeout_seconds: float = 30.0,
        client_ip: str | None = None,
    ) -> Dict[str, str]:
        if not self.client:
            raise AIServiceError("GROQ_API_KEY not configured")

        await asyncio.to_thread(self.ensure_budget_available, client_ip=client_ip)

        snippet = "\n".join(content.splitlines()[:200])
        last_exc: Exception = Exception("unknown error")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_seconds

        logger.info("Sending file analysis prompt to Groq for {}", file_path)

        try:
            for attempt in range(3):
                try:
                    remaining = max(0.1, deadline - loop.time())
                    return await asyncio.wait_for(
                        asyncio.to_thread(self._call_analyze_file, file_path, snippet),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError as exc:
                    last_exc = exc
                    if deadline <= loop.time():
                        raise AIServiceError(
                            f"AI file analysis timed out after {timeout_seconds}s"
                        ) from exc
                except AIMalformedResponseError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    retryable = self._is_retryable_rate_limit_error(exc) or self._is_json_validate_error(exc)
                    if not retryable or attempt == 2:
                        raise AIServiceError(str(exc)) from exc

                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise AIServiceError(
                        f"AI file analysis timed out after {timeout_seconds}s"
                    )

                wait = min(2.0, remaining)
                logger.warning(
                    "Groq rate limit hit for {}, waiting {:.1f}s before retry",
                    file_path,
                    wait,
                )
                await asyncio.sleep(wait)

            raise AIServiceError(str(last_exc))
        except AIBudgetExceededError:
            raise
        except AIServiceError:
            self.refund_budget(client_ip)
            raise