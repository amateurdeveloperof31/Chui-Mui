"""The sentences Chui-Mui shows when Ollama or its models are missing.

No imports on purpose, so the client, the launcher, the bridge and the
Settings page can all use the exact same wording.
"""

from __future__ import annotations

SETTINGS_WHERE = "Settings → Model & Runtime"

NO_MODELS = (
    "Ollama is running, but no models are installed. "
    "Install one, for example “ollama pull <model name>”, then pick it in "
    f"{SETTINGS_WHERE}."
)

NO_MODEL_SELECTED = f"No model is selected. Choose one in {SETTINGS_WHERE}."

NOT_INSTALLED = (
    "Ollama doesn't seem to be installed on this computer. "
    "Download it from https://ollama.com/download, then press Open Ollama again."
)

REMOTE_DOWN = (
    "Ollama isn't answering at {url}. That address is another computer, so Chui-Mui "
    "can't start it from here."
)


def not_installed_model(name: str) -> str:
    return (
        f"The model “{name}” isn't installed in Ollama. "
        f"Pick another in {SETTINGS_WHERE}, or install it with “ollama pull {name}”."
    )


def not_configured(names) -> str:
    """No model chosen. ``names`` is the installed list, or None if unknown."""
    if names is not None and len(names) == 0:
        return NO_MODELS
    return NO_MODEL_SELECTED


def model_problem(names, selected: str) -> str | None:
    """What is wrong with the models, or None when all is well.

    ``names`` is the installed list (None when Ollama could not be asked).
    """
    if names is None:
        return None
    if len(names) == 0:
        return NO_MODELS
    selected = (selected or "").strip()
    if not selected:
        return NO_MODEL_SELECTED
    if selected not in names and f"{selected}:latest" not in names:
        return not_installed_model(selected)
    return None
