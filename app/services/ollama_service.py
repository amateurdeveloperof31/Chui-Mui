import http.client
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import settings


class OllamaError(RuntimeError):
    """Raised when Ollama cannot complete a request."""


class OllamaService:
    """Local service boundary between Chui-Mui and Ollama."""

    def __init__(self) -> None:
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_model
        self.timeout = settings.ollama_timeout
        self.temperature = settings.ollama_temperature
        self.context_window = settings.ollama_context_window

    def chat(self, messages: list[dict[str, str]]) -> str:
        if not self.model.strip():
            raise OllamaError(
                "OLLAMA_MODEL is empty. Add OLLAMA_MODEL=<your model> "
                "to the project-root .env file."
            )

        if not messages:
            raise OllamaError("Cannot send an empty conversation to Ollama.")

        normalized_messages: list[dict[str, str]] = []

        for message in messages:
            role = str(message.get("role", "")).strip()
            content = str(message.get("content", "")).strip()

            if role not in {"system", "user", "assistant"}:
                raise OllamaError(f"Invalid message role: {role!r}")

            if content:
                normalized_messages.append({"role": role, "content": content})

        if not normalized_messages:
            raise OllamaError("Conversation contains no usable messages.")

        payload = {
            "model": self.model,
            "messages": normalized_messages,
            "stream": False,
            "options": {
                "temperature": self.temperature,
                # Without num_ctx Ollama silently falls back to its small
                # default window and drops the start of long chats.
                "num_ctx": self.context_window,
            },
        }

        request = Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))

        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            raise OllamaError(
                f"Ollama returned HTTP {exc.code}: {detail or exc.reason}"
            ) from exc

        except URLError as exc:
            raise OllamaError(
                f"Cannot reach Ollama at {self.base_url}: {exc.reason}"
            ) from exc

        except TimeoutError as exc:
            raise OllamaError(
                f"Ollama timed out after {self.timeout:g} seconds."
            ) from exc

        except (ConnectionError, http.client.HTTPException, OSError) as exc:
            # e.g. Ollama crashed or ran out of memory mid-reply.
            raise OllamaError(
                f"Lost the connection to Ollama at {self.base_url}: {exc}"
            ) from exc

        except json.JSONDecodeError as exc:
            raise OllamaError("Ollama returned invalid JSON.") from exc

        message = body.get("message", {}) if isinstance(body, dict) else {}
        content = message.get("content") if isinstance(message, dict) else None

        if not isinstance(content, str) or not content.strip():
            raise OllamaError("Ollama returned an empty response.")

        return content.strip()
