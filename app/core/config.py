"""Chui-Mui configuration.

Values come from the project-root ``.env`` file or the environment.
Only ``CHUI_*`` variables (plus the ``OLLAMA_*`` keys listed in
``.env.example``) are read. Unrelated system variables such as ``DEBUG``
or ``DATA_DIR`` set by other tools can never change or break Chui-Mui.
"""

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


def _ollama_key(name: str) -> AliasChoices:
    """Accept both ``OLLAMA_X`` (the original .env keys) and ``CHUI_OLLAMA_X``."""
    return AliasChoices(f"OLLAMA_{name}", f"CHUI_OLLAMA_{name}")


class Settings(BaseSettings):
    app_name: str = "Chui-Mui"
    app_id: str = "ChuiMui.Desktop"
    environment: str = "development"

    # How Chui-Mui addresses you on the Home page.
    user_name: str = "Raga"

    # Relative paths are resolved against the project root, not the
    # working directory, so a shortcut launch never opens a different DB.
    data_dir: Path = PROJECT_ROOT / "data"

    model_provider: str = "ollama"

    # DEBUG, INFO, WARNING or ERROR. Goes to data/logs/chui_mui.log.
    log_level: str = "INFO"

    ollama_model: str = Field("", validation_alias=_ollama_key("MODEL"))
    ollama_base_url: str = Field(
        "http://127.0.0.1:11434", validation_alias=_ollama_key("BASE_URL")
    )
    # Open Ollama when Chui-Mui starts (only if it isn't already running).
    ollama_autostart: bool = Field(False, validation_alias=_ollama_key("AUTOSTART"))
    ollama_timeout: float = Field(600.0, gt=0, validation_alias=_ollama_key("TIMEOUT"))
    ollama_temperature: float = Field(
        0.7, ge=0, le=2, validation_alias=_ollama_key("TEMPERATURE")
    )
    ollama_context_window: int = Field(
        8192, ge=1024, validation_alias=_ollama_key("CONTEXT_WINDOW")
    )

    # --- conversation memory (per chat; fixed when the chat is created) ---
    # "rolling": one summary that is rewritten as the chat grows.
    # "slots":   up to memory_slots separate summaries, then "Continue in a new chat".
    memory_mode: Literal["rolling", "slots"] = "rolling"
    memory_slots: int = Field(3, ge=2, le=5)

    # Shares of a chat's window (Settings > Advanced). Defaults are the tested ones.
    budget_reserve: float = Field(0.15, ge=0.05, le=0.30)
    budget_soft: float = Field(0.70, ge=0.50, le=0.90)
    budget_target: float = Field(0.50, ge=0.30, le=0.80)
    budget_summary: float = Field(0.15, ge=0.05, le=0.25)
    budget_seed: float = Field(0.10, ge=0.05, le=0.20)
    budget_pins: float = Field(0.10, ge=0.05, le=0.20)

    # Mobile bridge: off until you turn it on in Settings > Connections.
    bridge_enabled: bool = False
    bridge_port: int = Field(8000, ge=1024, le=65535)

    # Agent: lets Chui-Mui use tools on this computer, asking first. Off until turned on.
    agent_enabled: bool = False
    agent_max_steps: int = Field(6, ge=1, le=12)
    agent_remember_grants: bool = True   # offer "Allow for this chat"

    # Apps: asking before each kind of job. All on by default. Deleting or
    # overwriting files and anything sent off the computer always asks.
    apps_ask_all: bool = True            # off = jobs below run without asking
    apps_ask_open: bool = True           # opening apps and files
    apps_ask_print: bool = True
    apps_ask_office: bool = True         # creating Excel / Word files from templates
    apps_ask_media: bool = True          # play, pause, volume, Spotify links
    apps_ask_edit: bool = True           # changing an existing Word / Excel file
    apps_keep_backups: bool = True       # copy a file aside before it is changed

    # Optional instruction sent first in every chat (counts against its window).
    system_prompt: str = ""

    model_config = SettingsConfigDict(
        env_prefix="CHUI_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @field_validator("data_dir", mode="before")
    @classmethod
    def _resolve_data_dir(cls, value) -> Path:
        # A blank CHUI_DATA_DIR= means "use the default", never "the
        # current folder" (which would scatter a database in the project).
        if value is None or not str(value).strip():
            return PROJECT_ROOT / "data"

        path = Path(str(value).strip()).expanduser()
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @field_validator("memory_mode", mode="before")
    @classmethod
    def _check_memory_mode(cls, value) -> str:
        text = str(value or "rolling").strip().lower()
        return text if text in {"rolling", "slots"} else "rolling"

    @field_validator("log_level", mode="before")
    @classmethod
    def _check_log_level(cls, value) -> str:
        text = str(value or "INFO").strip().upper()
        return text if text in {"DEBUG", "INFO", "WARNING", "ERROR"} else "INFO"

    @property
    def attachments_dir(self) -> Path:
        return self.data_dir / "attachments"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def workspace_dir(self) -> Path:
        return self.data_dir / "workspace"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "chui_mui.db"


settings = Settings()
