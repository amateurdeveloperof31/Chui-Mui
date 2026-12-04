"""Token estimates, calibrated per chat from Ollama's real counts."""

from __future__ import annotations

DEFAULT_CHARS_PER_TOKEN = 4.0
IMAGE_TOKENS = 600          # flat estimate per attached image
MESSAGE_OVERHEAD = 8        # role markers / template per message
_MIN_CPT, _MAX_CPT = 1.5, 8.0


def estimate(text: str, chars_per_token: float = DEFAULT_CHARS_PER_TOKEN) -> int:
    if not text:
        return 0
    cpt = min(max(chars_per_token or DEFAULT_CHARS_PER_TOKEN, _MIN_CPT), _MAX_CPT)
    return int(len(text) / cpt) + 1


def estimate_message(text: str, chars_per_token: float = DEFAULT_CHARS_PER_TOKEN, images: int = 0) -> int:
    return estimate(text, chars_per_token) + MESSAGE_OVERHEAD + images * IMAGE_TOKENS


def calibrate(previous: float | None, sent_chars: int, real_tokens: int, image_count: int = 0, messages: int = 0) -> float | None:
    """New chars-per-token from a real count (smoothed). None if unusable."""
    text_tokens = real_tokens - image_count * IMAGE_TOKENS - messages * MESSAGE_OVERHEAD
    if sent_chars < 200 or text_tokens < 50:
        return previous
    observed = min(max(sent_chars / text_tokens, _MIN_CPT), _MAX_CPT)
    if previous is None:
        return round(observed, 3)
    return round(previous * 0.5 + observed * 0.5, 3)
