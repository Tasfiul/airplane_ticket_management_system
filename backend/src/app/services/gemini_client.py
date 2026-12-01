"""Async HTTP client for Google Gemini API (generateContent with tool calling)."""

import asyncio
import copy
import hashlib
import logging
import math
import re
from typing import Any
from fastapi import HTTPException, status
import httpx
from app.core.config import settings
from app.core.redis import get_redis_client

logger = logging.getLogger("app.gemini_client")

ACTIVE_MODEL_CACHE_PREFIX = "assistant:gemini:active_model"
MODEL_COOLDOWN_CACHE_PREFIX = "assistant:gemini:cooldown"
NO_THINKING_CACHE_PREFIX = "assistant:gemini:no_thinking"
ACTIVE_MODEL_CACHE_TTL_SECONDS = 300
DAILY_QUOTA_COOLDOWN_SECONDS = 600
NO_THINKING_CACHE_TTL_SECONDS = 3600
_RETRY_DELAY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)
_RETRY_MSG_RE = re.compile(r"retry(?:\s+after|\s+in)?\s+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


class GeminiClient:
    """Async REST client for Gemini generateContent backed by httpx.AsyncClient."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_http_client(self) -> httpx.AsyncClient:
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if (
            self._client is None
            or self._client.is_closed
            or (self._loop is not None and current_loop is not None and self._loop != current_loop)
        ):
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=5.0,
                    read=settings.GEMINI_TIMEOUT_SECONDS,
                    write=10.0,
                    pool=5.0,
                ),
                limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
            )
            self._loop = current_loop
        return self._client

    async def close(self) -> None:
        """Close the underlying httpx connection pool cleanly."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
        self._loop = None

    @staticmethod
    def _key_fingerprint(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]

    def _active_model_cache_key(self, api_key: str) -> str:
        return f"{ACTIVE_MODEL_CACHE_PREFIX}:{self._key_fingerprint(api_key)}"

    def _cooldown_cache_key(self, api_key: str, model: str) -> str:
        return f"{MODEL_COOLDOWN_CACHE_PREFIX}:{self._key_fingerprint(api_key)}:{model}"

    @staticmethod
    def _no_thinking_cache_key(model: str) -> str:
        return f"{NO_THINKING_CACHE_PREFIX}:{model}"

    def _base_candidate_models(self) -> list[str]:
        primary = settings.GEMINI_MODEL.strip()
        raw_fallbacks = getattr(settings, "GEMINI_FALLBACK_MODELS", "") or ""
        fallbacks = [m.strip() for m in raw_fallbacks.split(",") if m.strip()]
        seen: set[str] = set()
        ordered: list[str] = []
        for model in [primary, *fallbacks]:
            if model and model not in seen:
                seen.add(model)
                ordered.append(model)
        return ordered

    async def _get_model_routing_state(
        self, api_key: str
    ) -> tuple[list[str], set[str], int]:
        """Return (non_cooldown_models, models_without_thinking, min_cooldown_ttl)."""
        base = self._base_candidate_models()
        try:
            redis = get_redis_client()
            pipe = redis.pipeline(transaction=False)
            pipe.get(self._active_model_cache_key(api_key))
            for model in base:
                pipe.ttl(self._cooldown_cache_key(api_key, model))
            for model in base:
                pipe.exists(self._no_thinking_cache_key(model))
            results = await pipe.execute()

            cached = results[0]
            n = len(base)
            cooldown_ttls = results[1 : 1 + n]
            no_thinking_flags = results[1 + n : 1 + 2 * n]

            non_cooldown = [m for m, ttl_val in zip(base, cooldown_ttls) if int(ttl_val) <= 0]
            active_ttls = [int(ttl_val) for ttl_val in cooldown_ttls if int(ttl_val) > 0]
            min_cd_ttl = min(active_ttls) if active_ttls else 10

            if cached and cached in non_cooldown and cached != non_cooldown[0]:
                non_cooldown = [cached, *[m for m in non_cooldown if m != cached]]

            no_thinking_models = {
                m for m, flag in zip(base, no_thinking_flags) if int(flag) > 0
            }
            return non_cooldown, no_thinking_models, min_cd_ttl
        except Exception:
            return base, set(), 10

    async def _remember_active_model(self, api_key: str, model: str, primary: str) -> None:
        try:
            redis = get_redis_client()
            key = self._active_model_cache_key(api_key)
            if model == primary:
                await redis.delete(key)
            else:
                await redis.set(key, model, ex=ACTIVE_MODEL_CACHE_TTL_SECONDS)
        except Exception:
            pass

    async def _mark_model_cooldown(
        self,
        api_key: str,
        model: str,
        seconds: int,
        *,
        is_daily_quota: bool = False,
    ) -> None:
        try:
            redis = get_redis_client()
            ttl = (
                DAILY_QUOTA_COOLDOWN_SECONDS
                if is_daily_quota
                else max(5, min(120, int(seconds)))
            )
            await redis.set(self._cooldown_cache_key(api_key, model), "1", ex=ttl)
        except Exception:
            pass

    async def _mark_no_thinking_model(self, model: str) -> None:
        try:
            redis = get_redis_client()
            await redis.set(
                self._no_thinking_cache_key(model),
                "1",
                ex=NO_THINKING_CACHE_TTL_SECONDS,
            )
        except Exception:
            pass

    @staticmethod
    def _is_daily_quota_error(response: httpx.Response) -> bool:
        body_lower = (response.text or "").lower()
        return (
            "free_tier_requests" in body_lower
            or "requests_per_day" in body_lower
            or "requestsperday" in body_lower
            or "perday" in body_lower
        )

    @staticmethod
    def _extract_retry_after_seconds(response: httpx.Response) -> int:
        header_val = response.headers.get("retry-after")
        if header_val:
            try:
                return max(1, min(60, math.ceil(float(header_val))))
            except ValueError:
                pass

        try:
            err_json = response.json()
            err_obj = err_json.get("error") or {}
            for detail in err_obj.get("details") or []:
                if isinstance(detail, dict) and detail.get("retryDelay"):
                    match = _RETRY_DELAY_RE.search(str(detail["retryDelay"]))
                    if match:
                        return max(1, min(60, math.ceil(float(match.group(1)))))
            msg = str(err_obj.get("message") or "")
            msg_match = _RETRY_MSG_RE.search(msg)
            if msg_match:
                return max(1, min(60, math.ceil(float(msg_match.group(1)))))
        except Exception:
            pass

        return 10

    @staticmethod
    def _has_thought_signature(contents: list[dict[str, Any]]) -> bool:
        for item in contents:
            for part in item.get("parts") or []:
                if isinstance(part, dict) and "thoughtSignature" in part:
                    return True
        return False

    @staticmethod
    def _strip_thought_signatures(contents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cleaned = copy.deepcopy(contents)
        for item in cleaned:
            for part in item.get("parts") or []:
                if isinstance(part, dict):
                    part.pop("thoughtSignature", None)
        return cleaned

    @staticmethod
    def _thinking_config_for_model(
        model: str, no_thinking_models: set[str]
    ) -> dict[str, Any] | None:
        if model in no_thinking_models:
            return None
        lower = model.lower()
        if lower.startswith("gemini-3"):
            if "flash-lite" in lower:
                return {"thinkingLevel": "minimal"}
            return {"thinkingLevel": "low"}
        if lower.startswith("gemini-2.5") or "flash-latest" in lower:
            return {"thinkingBudget": 0}
        return None

    @staticmethod
    def _build_payload(
        *,
        system_instruction: str,
        contents: list[dict[str, Any]],
        function_declarations: list[dict[str, Any]],
        temperature: float,
        thinking_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        generation_config: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": 2048,
        }
        if thinking_config is not None:
            generation_config["thinkingConfig"] = thinking_config

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": generation_config,
        }
        if function_declarations:
            payload["tools"] = [{"functionDeclarations": function_declarations}]
            payload["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        return payload

    async def _post_with_compat_retry(
        self,
        *,
        client: httpx.AsyncClient,
        url: str,
        api_key: str,
        model: str,
        system_instruction: str,
        active_contents: list[dict[str, Any]],
        function_declarations: list[dict[str, Any]],
        temperature: float,
        thinking_config: dict[str, Any] | None,
        has_thought_sig: bool,
    ) -> tuple[httpx.Response | None, list[dict[str, Any]], bool, str | None]:
        """Execute POST with safe exception handling and automatic 400 compatibility retries.

        Returns (response, active_contents, has_thought_sig, error_kind)
        where error_kind is None | 'timeout' | 'network'.
        """
        current_thinking = thinking_config
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }

        for _ in range(3):
            payload = self._build_payload(
                system_instruction=system_instruction,
                contents=active_contents,
                function_declarations=function_declarations,
                temperature=temperature,
                thinking_config=current_thinking,
            )
            try:
                response = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException:
                return None, active_contents, has_thought_sig, "timeout"
            except httpx.RequestError as exc:
                logger.warning(f"Gemini request network error on '{model}': {exc}")
                return None, active_contents, has_thought_sig, "network"

            if response.status_code != 400:
                return response, active_contents, has_thought_sig, None

            err_lower = response.text.lower()
            if current_thinking is not None and "thinking" in err_lower:
                current_thinking = None
                await self._mark_no_thinking_model(model)
                continue

            if has_thought_sig and ("thought" in err_lower or "signature" in err_lower):
                active_contents = self._strip_thought_signatures(active_contents)
                has_thought_sig = False
                continue

            return response, active_contents, has_thought_sig, None

        return response, active_contents, has_thought_sig, None

    async def generate_content(
        self,
        *,
        system_instruction: str,
        contents: list[dict[str, Any]],
        function_declarations: list[dict[str, Any]],
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Execute a Gemini generateContent request with fallback, cooldowns, and compat recovery."""
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_424_FAILED_DEPENDENCY,
                detail={
                    "error": "Assistant Not Configured",
                    "message": "GEMINI_API_KEY is not configured in backend/.env.",
                },
            )

        base_url = settings.GEMINI_API_BASE_URL.rstrip("/")
        client = self._get_http_client()
        models, no_thinking_models, min_cd_ttl = await self._get_model_routing_state(api_key)
        primary_model = settings.GEMINI_MODEL.strip()

        if not models:
            retry_secs = max(1, min(60, min_cd_ttl))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "Assistant Quota Exceeded",
                    "message": f"Gemini API rate limit reached. Please wait {retry_secs}s and try again.",
                },
                headers={"Retry-After": str(retry_secs)},
            )

        response: httpx.Response | None = None
        selected_model = models[0]
        saw_429 = False
        min_retry_after = 60
        last_timeout = False
        last_network_error = False
        transient_503_models: list[str] = []
        active_contents = contents
        has_thought_sig = self._has_thought_signature(contents)

        for idx, model in enumerate(models):
            selected_model = model
            url = f"{base_url}/models/{model}:generateContent"
            thinking_cfg = self._thinking_config_for_model(model, no_thinking_models)

            response, active_contents, has_thought_sig, err_kind = await self._post_with_compat_retry(
                client=client,
                url=url,
                api_key=api_key,
                model=model,
                system_instruction=system_instruction,
                active_contents=active_contents,
                function_declarations=function_declarations,
                temperature=temperature,
                thinking_config=thinking_cfg,
                has_thought_sig=has_thought_sig,
            )

            if err_kind == "timeout":
                last_timeout = True
                if idx < len(models) - 1:
                    logger.warning(f"Gemini model '{model}' timed out; trying fallback model...")
                continue
            if err_kind == "network":
                last_network_error = True
                if idx < len(models) - 1:
                    logger.warning(f"Gemini model '{model}' network error; trying fallback model...")
                continue

            assert response is not None
            if response.status_code in (401, 403):
                break

            if response.status_code == 429:
                saw_429 = True
                retry_sec = self._extract_retry_after_seconds(response)
                min_retry_after = min(min_retry_after, retry_sec)
                await self._mark_model_cooldown(
                    api_key,
                    model,
                    retry_sec,
                    is_daily_quota=self._is_daily_quota_error(response),
                )
                if idx < len(models) - 1:
                    logger.warning(
                        f"Gemini model '{model}' hit HTTP 429 (retry in {retry_sec}s); trying fallback model..."
                    )
                    continue
                break

            if response.status_code == 503:
                transient_503_models.append(model)
                if idx < len(models) - 1:
                    logger.warning(
                        f"Gemini model '{model}' returned HTTP 503; trying fallback model..."
                    )
                    continue
                break

            if response.status_code in (404, 500, 502, 504) and idx < len(models) - 1:
                logger.warning(
                    f"Gemini model '{model}' returned HTTP {response.status_code}; trying fallback model..."
                )
                continue
            break

        # One brief retry on a transient 503 candidate when all fallback candidates failed
        if (response is None or response.status_code >= 400) and transient_503_models:
            retry_model = transient_503_models[0]
            await asyncio.sleep(0.35)
            selected_model = retry_model
            url = f"{base_url}/models/{retry_model}:generateContent"
            thinking_cfg = self._thinking_config_for_model(retry_model, no_thinking_models)
            retry_resp, active_contents, has_thought_sig, retry_err = await self._post_with_compat_retry(
                client=client,
                url=url,
                api_key=api_key,
                model=retry_model,
                system_instruction=system_instruction,
                active_contents=active_contents,
                function_declarations=function_declarations,
                temperature=temperature,
                thinking_config=thinking_cfg,
                has_thought_sig=has_thought_sig,
            )
            if retry_err == "timeout":
                last_timeout = True
            elif retry_err == "network":
                last_network_error = True
            elif retry_resp is not None:
                response = retry_resp
                if response.status_code == 429:
                    saw_429 = True
                    retry_sec = self._extract_retry_after_seconds(response)
                    min_retry_after = min(min_retry_after, retry_sec)
                    await self._mark_model_cooldown(
                        api_key,
                        retry_model,
                        retry_sec,
                        is_daily_quota=self._is_daily_quota_error(response),
                    )

        if response is not None and response.status_code in (401, 403):
            raise HTTPException(
                status_code=status.HTTP_424_FAILED_DEPENDENCY,
                detail={
                    "error": "Assistant Auth Error",
                    "message": "Configured GEMINI_API_KEY in .env was rejected by Google AI Studio.",
                },
            )

        if (response is None or response.status_code >= 400) and saw_429:
            retry_secs = min_retry_after if min_retry_after <= 60 else 10
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "Assistant Quota Exceeded",
                    "message": f"Gemini API rate limit reached. Please wait {retry_secs}s and try again.",
                },
                headers={"Retry-After": str(retry_secs)},
            )

        if response is None and last_timeout:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail={
                    "error": "Assistant Timeout",
                    "message": "Gemini API request timed out. Please try again.",
                },
            )

        if response is None and last_network_error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "error": "Assistant Upstream Error",
                    "message": "Unable to reach the Gemini API service.",
                },
            )

        assert response is not None

        if response.status_code >= 400:
            err_msg = "Gemini API rejected the request."
            try:
                err_json = response.json()
                err_msg = err_json.get("error", {}).get("message") or err_msg
            except Exception:
                pass
            logger.warning(f"Gemini API HTTP {response.status_code}: {err_msg}")
            if response.status_code == 503:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={
                        "error": "Assistant Temporarily Busy",
                        "message": "Gemini service is temporarily experiencing high demand. Please try again in a moment.",
                    },
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "error": "Assistant Upstream Error",
                    "message": err_msg,
                },
            )

        await self._remember_active_model(api_key, selected_model, primary_model)

        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            block_reason = (data.get("promptFeedback") or {}).get("blockReason")
            if block_reason:
                return {
                    "content": {
                        "role": "model",
                        "parts": [
                            {
                                "text": "I could not process that request due to safety filters. Please rephrase your flight booking details."
                            }
                        ],
                    }
                }
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "error": "Assistant Empty Response",
                    "message": "Gemini returned no response candidates.",
                },
            )

        return candidates[0]


gemini_client = GeminiClient()
