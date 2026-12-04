"""The one place Chui-Mui talks to Ollama.

Replaces the early ``OllamaService`` with Vaartaa's client: chat with
usage numbers, model list, version, running models, model details and an
online check. Differences from Vaartaa, on purpose:

* failures raise typed errors (see ``app.core.errors``); Vaartaa returned
  the text "Error communicating with Ollama." as if the assistant said it
* optional statistics fields never turn a good reply into an error
* settings are read live from the config object it is given, so a later
  runtime-settings layer can swap one in
* logging, not print

Not here yet: memory summaries (Batch 6) and model preload/unload
(Batch 9).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import requests

from app.core.config import Settings
from app.core.constants import ROLES
from app.services import ollama_messages as messages
from app.core.errors import (
    ModelNotConfiguredError,
    ModelNotFoundError,
    NoModelsError,
    OllamaError,
    OllamaResponseError,
    OllamaTimeoutError,
    OllamaUnavailableError,
)

log = logging.getLogger("chui.ollama")

SHORT_TIMEOUT = 5.0      # list / version / running models
DETAILS_TIMEOUT = 8.0    # model details
ONLINE_TIMEOUT = 3.0


@dataclass(frozen=True)
class ChatResult:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_seconds: float | None = None
    load_seconds: float | None = None
    tokens_per_second: float | None = None
    done_reason: str | None = None


@dataclass(frozen=True)
class ToolChatResult:
    content: str
    tool_calls: tuple[dict, ...]     # each {"name": str, "arguments": dict}
    message: dict                    # the assistant message to keep in the history
    prompt_tokens: int = 0
    done_reason: str | None = None


def _seconds(value: Any) -> float | None:
    try:
        return round(int(value) / 1_000_000_000, 3)
    except (TypeError, ValueError):
        return None


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


class OllamaClient:
    def __init__(self, config: Settings) -> None:
        self._config = config

    # ---------------------------------------------------------- settings

    @property
    def base_url(self) -> str:
        return str(self._config.ollama_base_url).rstrip("/")

    @property
    def model(self) -> str:
        return str(self._config.ollama_model).strip()

    # ---------------------------------------------------------- chat

    def chat(self, messages: list[dict[str, str]]) -> str:
        return self.chat_with_usage(messages).content

    def chat_with_usage(
        self,
        messages: list[dict],
        *,
        num_ctx: int | None = None,
        temperature: float | None = None,
        num_predict: int | None = None,
        allow_empty: bool = False,
    ) -> ChatResult:
        """One non-streaming chat call.

        ``num_ctx`` is the chat's own fixed window (defaults to the setting).
        A message may carry ``"images": [base64, ...]`` for vision models.
        """
        if not self.model:
            raise self._no_model_error()

        cleaned = self._clean_messages(messages)

        payload = {
            "model": self.model,
            "messages": cleaned,
            "stream": False,
            "options": {
                "temperature": self._config.ollama_temperature if temperature is None else temperature,
                # Without num_ctx Ollama silently falls back to its small
                # default window and drops the start of long chats.
                "num_ctx": int(num_ctx or self._config.ollama_context_window),
            },
        }
        if num_predict:
            payload["options"]["num_predict"] = int(num_predict)

        data = self._request("POST", "/api/chat", json=payload, timeout=self._config.ollama_timeout)

        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None

        if not isinstance(content, str):
            content = ""

        if not content.strip() and not allow_empty:
            raise OllamaResponseError(
                f"Ollama returned an empty response (done reason: {data.get('done_reason')!r})."
            )

        prompt_tokens = _count(data.get("prompt_eval_count"))
        completion_tokens = _count(data.get("eval_count"))
        eval_seconds = _seconds(data.get("eval_duration"))
        speed = round(completion_tokens / eval_seconds, 2) if eval_seconds else None

        result = ChatResult(
            content=content.strip(),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_seconds=_seconds(data.get("total_duration")),
            load_seconds=_seconds(data.get("load_duration")),
            tokens_per_second=speed,
            done_reason=data.get("done_reason") if isinstance(data.get("done_reason"), str) else None,
        )
        log.debug(
            "chat reply: %s prompt tokens, %s reply tokens, %ss total, %s tok/s",
            prompt_tokens, completion_tokens, result.total_seconds, speed,
        )
        return result

    def chat_with_tools(self, messages: list[dict], tools: list[dict] | None, *, num_ctx: int | None = None) -> ToolChatResult:
        """One model turn that may ask for tools. Messages are passed as given
        (assistant tool calls and ``tool`` results included)."""
        if not self.model:
            raise self._no_model_error()
        if not messages:
            raise OllamaError("Cannot send an empty conversation to Ollama.")

        payload: dict = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": self._config.ollama_temperature,
                "num_ctx": int(num_ctx or self._config.ollama_context_window),
            },
        }
        if tools:
            payload["tools"] = tools

        data = self._request("POST", "/api/chat", json=payload, timeout=self._config.ollama_timeout)
        message = data.get("message") if isinstance(data.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), str) else ""

        calls: list[dict] = []
        for raw in message.get("tool_calls") or []:
            function = raw.get("function") if isinstance(raw, dict) else None
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except ValueError:
                        arguments = None
                calls.append({"name": function["name"], "arguments": arguments if isinstance(arguments, dict) else {}})

        kept = {"role": "assistant", "content": content.strip()}
        if calls:
            kept["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
        return ToolChatResult(
            content=content.strip(),
            tool_calls=tuple(calls),
            message=kept,
            prompt_tokens=_count(data.get("prompt_eval_count")),
            done_reason=data.get("done_reason") if isinstance(data.get("done_reason"), str) else None,
        )

    def summarize(self, system: str, prompt: str, *, num_ctx: int, max_tokens: int) -> str:
        """A low-temperature, short call used to write memory summaries."""
        result = self.chat_with_usage(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            num_ctx=num_ctx,
            temperature=0.0,
            num_predict=max(64, int(max_tokens)),
        )
        return result.content

    @staticmethod
    def _clean_messages(messages: list[dict]) -> list[dict]:
        if not messages:
            raise OllamaError("Cannot send an empty conversation to Ollama.")

        cleaned: list[dict] = []

        for message in messages:
            role = str(message.get("role", "")).strip()
            content = str(message.get("content", "")).strip()

            if role not in ROLES:
                raise OllamaError(f"Invalid message role: {role!r}")

            images = message.get("images")
            if content or images:
                item: dict = {"role": role, "content": content}
                if images:
                    item["images"] = list(images)
                cleaned.append(item)

        if not cleaned:
            raise OllamaError("Conversation contains no usable messages.")

        return cleaned

    # ---------------------------------------------------------- models

    def list_model_names(self) -> list[str]:
        data = self._request("GET", "/api/tags", timeout=SHORT_TIMEOUT)
        models = data.get("models", [])

        if not isinstance(models, list):
            raise OllamaResponseError("Ollama returned an invalid model list.")

        names = []
        for model in models:
            if isinstance(model, dict):
                name = model.get("name") or model.get("model")
                if isinstance(name, str) and name.strip():
                    names.append(name.strip())

        return sorted(dict.fromkeys(names), key=str.casefold)

    def get_version(self) -> str:
        data = self._request("GET", "/api/version", timeout=SHORT_TIMEOUT)
        version = data.get("version")

        if not isinstance(version, str) or not version.strip():
            raise OllamaResponseError("Ollama did not return a valid version.")

        return version.strip()

    def get_running_models(self) -> list[dict]:
        data = self._request("GET", "/api/ps", timeout=SHORT_TIMEOUT)
        models = data.get("models", [])

        if not isinstance(models, list):
            raise OllamaResponseError("Ollama returned an invalid running-model list.")

        return [m for m in models if isinstance(m, dict)]

    def get_model_details(self, model_name: str | None = None) -> dict:
        target = str(model_name or self.model).strip()

        if not target:
            raise ModelNotConfiguredError("A model name is required to inspect its capabilities.")

        return self._request("POST", "/api/show", json={"model": target}, timeout=DETAILS_TIMEOUT)

    def is_online(self) -> bool:
        try:
            self._request("GET", "/api/tags", timeout=ONLINE_TIMEOUT)
            return True
        except OllamaError:
            return False

    # ---------------------------------------------------------- explaining a missing model

    def installed_names(self) -> list[str] | None:
        """The installed model names, or None if Ollama can't be asked."""
        try:
            return self.list_model_names()
        except OllamaError:
            return None

    def _no_model_error(self) -> ModelNotConfiguredError:
        """No model chosen. Says "no models installed" when that is the real problem."""
        return ModelNotConfiguredError(messages.not_configured(self.installed_names()))

    def _explain_not_found(self, error: ModelNotFoundError, name: str) -> ModelNotFoundError:
        names = self.installed_names()
        if names is not None and len(names) == 0:
            return NoModelsError(messages.NO_MODELS)
        if name:
            return ModelNotFoundError(messages.not_installed_model(name))
        return error

    # ---------------------------------------------------------- transport

    def _request(self, method: str, path: str, *, json: dict | None = None, timeout: float) -> dict:
        url = f"{self.base_url}{path}"

        try:
            response = requests.request(method, url, json=json, timeout=timeout)

        except requests.exceptions.Timeout as error:
            raise OllamaTimeoutError(f"Ollama timed out after {timeout:g} seconds.") from error

        except requests.exceptions.ConnectionError as error:
            raise OllamaUnavailableError(
                f"Cannot reach Ollama at {self.base_url}. Is it running? "
                f"You can open it from {messages.SETTINGS_WHERE}."
            ) from error

        except requests.exceptions.RequestException as error:
            raise OllamaUnavailableError(f"Lost the connection to Ollama at {self.base_url}: {error}") from error

        if response.status_code >= 400:
            error = self._http_error(response, json)
            if isinstance(error, ModelNotFoundError) and path != "/api/tags":
                error = self._explain_not_found(error, (json or {}).get("model", ""))
            raise error

        try:
            data = response.json()
        except ValueError as error:
            raise OllamaResponseError("Ollama returned invalid JSON.") from error

        if not isinstance(data, dict):
            raise OllamaResponseError("Ollama returned an unexpected reply.")

        return data

    @staticmethod
    def _http_error(response: requests.Response, payload: dict | None) -> OllamaError:
        detail = ""
        try:
            body = response.json()
            detail = str(body.get("error", "")) if isinstance(body, dict) else ""
        except ValueError:
            detail = (response.text or "").strip()[:300]

        if response.status_code == 404 and "model" in detail.lower():
            name = (payload or {}).get("model", "")
            return ModelNotFoundError(
                f"Ollama does not have the model {name!r}. Pull it with: ollama pull {name}"
                if name else f"Ollama does not have that model: {detail}"
            )

        return OllamaResponseError(f"Ollama returned HTTP {response.status_code}: {detail or response.reason}")
