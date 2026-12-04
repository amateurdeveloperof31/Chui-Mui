"""Chui-Mui desktop entry point.

    python main.py          launch the desktop app
    python main.py --info   print the active configuration and exit
"""

import sys


def load_settings():
    """Import the configuration, reporting a bad .env clearly instead of
    crashing with a traceback (or silently, under pythonw.exe)."""
    try:
        from app.core.config import settings
    except Exception as error:  # noqa: BLE001 - reported clearly below
        if _is_settings_error(error):
            message = (
                "Chui-Mui could not read its settings.\n\n"
                f"{error}\n\n"
                "Check your .env file against .env.example."
            )
        else:
            message = (
                "Chui-Mui could not start.\n\n"
                f"{type(error).__name__}: {error}\n\n"
                "Try: pip install -r requirements.txt"
            )

        print(message, file=sys.stderr)

        if "--info" not in sys.argv[1:]:
            show_startup_error(message)

        sys.exit(1)

    return settings


def _is_settings_error(error: Exception) -> bool:
    try:
        from pydantic import ValidationError
    except ImportError:
        return False

    return isinstance(error, (ValidationError, UnicodeDecodeError))


def show_startup_error(message: str) -> None:
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication(sys.argv)

        try:
            from ui.components.dialogs import notice
            from ui.theme import apply_light_palette

            apply_light_palette(app)
            notice(None, "Chui-Mui could not start", message)
        except Exception:  # noqa: BLE001 - fall back to the plain Qt box
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.critical(None, "Chui-Mui", message)

        del app
    except Exception:  # noqa: BLE001 - the message was already printed
        pass


def print_info(settings) -> None:
    print(f"Assistant: {settings.app_name}")
    print(f"Environment: {settings.environment}")
    print(f"Data directory: {settings.data_dir}")
    print(f"Database: {settings.database_path}")
    print(f"Logs: {settings.logs_dir}")
    print(f"Model provider: {settings.model_provider}")
    print(f"Ollama: {settings.ollama_base_url}")
    print(f"Model: {settings.ollama_model or '(not set — add OLLAMA_MODEL to .env)'}")
    print(f"Context window: {settings.ollama_context_window}")


def set_windows_app_id(app_id: str) -> None:
    # Gives the app its own taskbar identity instead of grouping under python.exe.
    if sys.platform != "win32":
        return

    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError):
        pass


def run_app(settings) -> int:
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow
    from ui.theme import apply_light_palette

    set_windows_app_id(settings.app_id)

    app = QApplication(sys.argv)
    app.setApplicationName(settings.app_name)
    apply_light_palette(app)

    window = MainWindow()
    app.aboutToQuit.connect(window.core.close)
    window.show()

    return app.exec()


def main() -> None:
    settings = load_settings()

    if "--info" in sys.argv[1:]:
        print_info(settings)
        return

    sys.exit(run_app(settings))


if __name__ == "__main__":
    main()
