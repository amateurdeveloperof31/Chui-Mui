"""The shared, Qt-free core every module receives.

Built once at startup by ``build_core_context()`` and passed down, instead
of each widget constructing its own repository or service (Vaartaa kept
these as module-level singletons; passing them keeps modules testable and
independent of import order). Later batches add the conversation engine,
settings and the agent tool registry here.
"""

from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass

from app.capabilities.model_capabilities import ModelCapabilitiesService
from app.core.config import Settings, settings
from app.core.logging_setup import configure_logging
from app.memory.activity_log import ActivityLog
from app.memory.attachments import MessageAttachmentRepository
from app.memory.chats import ChatRepository
from app.memory.database import Database
from app.memory.devices import TrustedDeviceRepository
from app.memory.memories import ChatMemoryRepository
from app.agent.service import AgentService
from app.apps.ai_tasks import AiTasks
from app.apps.catalog import AllowedApps
from app.apps.office import default_engine
from app.apps.system import default_ops
from app.apps.tools import AppsService
from app.conversation.service import ConversationEngine
from app.core.settings_store import SettingsStore
from app.bridge.service import BridgeService
from app.memory.jobs import JobRepository
from app.memory.messages import MessageRepository
from app.services.chat_store import ChatStore
from app.services.ollama_client import OllamaClient
from app.services.ollama_launcher import OllamaLauncher


@dataclass(frozen=True)
class CoreContext:
    config: Settings
    database: Database

    # What pages use.
    chats: ChatStore
    activity: ActivityLog
    ollama: OllamaClient
    capabilities: ModelCapabilitiesService

    # Repositories, for the services that arrive in later batches.
    chat_repo: ChatRepository
    message_repo: MessageRepository
    attachments: MessageAttachmentRepository
    memories: ChatMemoryRepository
    conversation: ConversationEngine
    settings: SettingsStore
    devices: TrustedDeviceRepository
    # Set right after construction (it needs the context itself).
    bridge: BridgeService | None = None
    agent: AgentService | None = None
    launcher: OllamaLauncher | None = None
    apps: AppsService | None = None
    jobs: JobRepository | None = None

    def close(self) -> None:
        if self.bridge is not None:
            self.bridge.stop()
        self.database.close()


def build_core_context(config: Settings | None = None) -> CoreContext:
    config = config or settings
    configure_logging(config)

    database = Database(config.database_path, config.backups_dir)
    settings_store = SettingsStore(config)
    settings_store.load()

    database.initialize()

    chat_repo = ChatRepository(database)
    message_repo = MessageRepository(database)
    ollama = OllamaClient(config)

    attachments = MessageAttachmentRepository(database)
    memories = ChatMemoryRepository(database)
    jobs = JobRepository(database)
    capabilities = ModelCapabilitiesService(ollama)
    conversation = ConversationEngine(
        config=config,
        chat_repo=chat_repo,
        message_repo=message_repo,
        attachment_repo=attachments,
        memory_repo=memories,
        ollama=ollama,
        capabilities=capabilities,
        job_repo=jobs,
    )

    core = CoreContext(
        config=config,
        database=database,
        chats=ChatStore(chat_repo, message_repo, config),
        activity=ActivityLog(database),
        ollama=ollama,
        capabilities=capabilities,
        chat_repo=chat_repo,
        message_repo=message_repo,
        attachments=attachments,
        memories=memories,
        conversation=conversation,
        settings=settings_store,
        devices=TrustedDeviceRepository(database),
    )
    object.__setattr__(core, "jobs", jobs)
    object.__setattr__(core, "bridge", BridgeService(core))
    agent = AgentService(config, ollama, capabilities, core.activity, config.data_dir)
    object.__setattr__(core, "agent", agent)
    conversation.agent = agent
    apps = AppsService(AllowedApps(config.data_dir), agent.folders, default_ops(), config=config,
                       engine=default_engine(), backup_dir=Path(config.data_dir) / "backups")
    agent.add_tools(apps.tools())
    agent.relaxed = apps.relaxed
    apps.ai = AiTasks(config.data_dir, ollama, conversation.model_lock)
    object.__setattr__(core, "apps", apps)
    object.__setattr__(core, "launcher", OllamaLauncher(config, ollama))
    return core
