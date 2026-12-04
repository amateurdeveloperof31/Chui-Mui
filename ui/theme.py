"""Application stylesheet, generated from ``ui/styles/tokens.py``.

Surfaces, shadows and buttons are painted by ``ui/components/surfaces.py``;
this stylesheet only covers text, inputs, lists and Qt-native widgets.
"""

from PySide6.QtGui import QColor, QPalette

from ui.styles import tokens as t

APP_STYLE = f"""
/* =========================================================
   BASE
   ========================================================= */

QMainWindow,
QWidget#app_shell {{
    background: {t.SURFACE};
}}

QWidget {{
    color: {t.TEXT};
    font-family: {t.FONT_FAMILY};
    font-size: {t.FONT_SIZE_BODY}px;
}}

QLabel {{
    background: transparent;
}}

QToolTip {{
    background: {t.TEXT_STRONG};
    color: #FFFFFF;
    border: none;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QMenu {{
    background: #FFFFFF;
    color: {t.TEXT};
    border: 1px solid #DCE4EF;
    border-radius: 12px;
    padding: 6px;
}}

QMenu::item {{
    border-radius: 8px;
    padding: 8px 26px 8px 12px;
}}

QMenu::item:selected {{
    background: {t.SURFACE_SELECTED};
    color: {t.PRIMARY_TEXT};
}}


/* =========================================================
   SIDEBAR
   ========================================================= */

QLabel#brand_name {{
    color: {t.TEXT_STRONG};
    font-size: 26px;
    font-weight: 600;
}}

QLabel#brand_tagline {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QLabel#online_status {{
    color: {t.SUCCESS};
    font-size: {t.FONT_SIZE_SMALL}px;
    font-weight: 600;
}}

QLabel#sidebar_status_text {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
}}

/* =========================================================
   TOP COMMAND + HERO
   ========================================================= */

QFrame#hero {{
    background: transparent;
    border: none;
}}

QLabel#greeting {{
    color: {t.TEXT_STRONG};
    font-size: {t.FONT_SIZE_DISPLAY}px;
    font-weight: 600;
}}

QLabel#intro {{
    color: {t.TEXT_MUTED};
    font-size: 16px;
}}


/* =========================================================
   COMMAND BAR
   ========================================================= */

QLineEdit#command_input {{
    background: transparent;
    color: {t.TEXT};
    border: none;
    padding: 12px 6px;
    font-size: 15px;
    selection-background-color: #B9CEF2;
}}

NeuButton#quick_action {{
    font-size: 13px;
}}


/* =========================================================
   SECTIONS + CARDS
   ========================================================= */

QLabel#section_heading {{
    color: {t.TEXT_STRONG};
    font-size: {t.FONT_SIZE_SECTION}px;
    font-weight: 600;
}}

QLabel#panel_title {{
    color: {t.TEXT_STRONG};
    font-size: 15px;
    font-weight: 600;
}}

QLabel#quick_card_title {{
    color: {t.TEXT_STRONG};
    font-size: 15px;
    font-weight: 600;
}}

QLabel#quick_card_description {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QFrame#activity_row {{
    background: transparent;
    border: none;
}}

QLabel#activity_name {{
    color: {t.TEXT_BODY};
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QLabel#activity_time {{
    color: {t.TEXT_FAINT};
    font-size: {t.FONT_SIZE_CAPTION}px;
}}

QProgressBar {{
    background: #D9E3EF;
    border: none;
    border-radius: 3px;
    min-height: 7px;
    max-height: 7px;
}}

QProgressBar::chunk {{
    background: {t.PRIMARY};
    border-radius: 3px;
}}


/* =========================================================
   SCROLLING
   ========================================================= */

QStackedWidget#main_pages,
QWidget#content_area,
QScrollArea#page_scroll,
QWidget#page_scroll_viewport,
QScrollArea#card_scroll,
QWidget#card_scroll_viewport,
QWidget#card_body,
QWidget#workspace {{
    background: transparent;
    border: none;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 0 4px 2px;
}}

QScrollBar::handle:vertical {{
    background: #C3D2E6;
    min-height: 48px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical:hover {{
    background: #A9BDD8;
}}

QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {{
    background: transparent;
}}


/* =========================================================
   CHAT PAGE
   ========================================================= */

QWidget#chat_view,
QWidget#chat_header,
QScrollArea#chat_scroll,
QWidget#chat_messages {{
    background: transparent;
    border: none;
}}

QLabel#chat_status_line {{
    color: {t.TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 600;
}}

QLabel#chat_title {{
    color: {t.TEXT_STRONG};
    font-size: {t.FONT_SIZE_TITLE}px;
    font-weight: 600;
}}

QLabel#chat_empty_state {{
    color: {t.TEXT_MUTED};
    font-size: 15px;
    padding: 60px 0;
}}

QFrame#chat_user_bubble {{
    background: {t.PRIMARY};
    border: none;
    border-radius: 18px;
}}

QFrame#chat_assistant_bubble,
QFrame#chat_thinking_bubble {{
    background: {t.SURFACE_BUBBLE};
    border: 1px solid rgba(255, 255, 255, 220);
    border-radius: 18px;
}}

QTextBrowser#chat_user_text {{
    background: transparent;
    border: none;
    color: {t.TEXT_ON_PRIMARY};
    font-size: {t.FONT_SIZE_BODY}px;
    selection-background-color: rgba(255, 255, 255, 90);
    selection-color: #FFFFFF;
}}

QTextBrowser#chat_assistant_text {{
    background: transparent;
    border: none;
    color: #203B62;
    font-size: {t.FONT_SIZE_BODY}px;
    selection-background-color: #B9CEF2;
    selection-color: {t.TEXT_STRONG};
}}

QFrame#chat_thinking_bubble QTextBrowser#chat_assistant_text {{
    color: {t.TEXT_MUTED};
    font-style: italic;
}}

QLineEdit#chat_input {{
    background: transparent;
    color: {t.TEXT};
    border: none;
    padding: 10px 4px;
    font-size: 15px;
    selection-background-color: #B9CEF2;
}}

QLineEdit#chat_input:disabled {{
    color: {t.TEXT_FAINT};
}}

/* =========================================================
   MODULE PAGES
   ========================================================= */

QLabel#page_title {{
    color: {t.TEXT_STRONG};
    font-size: 28px;
    font-weight: 600;
    padding-left: 6px;
}}

QLabel#page_subtitle {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_BODY}px;
    padding-left: 6px;
}}

QLabel#settings_label {{
    color: {t.TEXT_SECONDARY};
    font-size: 14px;
    font-weight: 600;
}}

QLabel#settings_value {{
    color: {t.TEXT_STRONG};
    font-size: 13px;
    font-weight: 600;
}}

QLabel#settings_hint {{
    color: {t.TEXT_FAINT};
    font-size: {t.FONT_SIZE_CAPTION}px;
    font-family: "Cascadia Mono", "Consolas", monospace;
}}

QLabel#settings_note {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QLabel#coming_soon_title {{
    color: {t.TEXT_STRONG};
    font-size: 26px;
    font-weight: 600;
}}

QLabel#coming_soon_badge {{
    background: {t.SURFACE_SOFT};
    color: {t.PRIMARY_TEXT};
    border-radius: 10px;
    padding: 3px 12px;
    font-size: {t.FONT_SIZE_SMALL}px;
    font-weight: 600;
}}

QLabel#coming_soon_text {{
    color: {t.TEXT_SECONDARY};
    font-size: {t.FONT_SIZE_BODY}px;
}}


/* =========================================================
   CONVERSATIONS
   ========================================================= */

/* =========================================================
   LIVE HOME
   ========================================================= */

QLineEdit#top_command_input {{
    background: transparent;
    color: {t.TEXT};
    border: none;
    padding: 9px 2px;
    font-size: 15px;
    selection-background-color: #B9CEF2;
}}

QLineEdit#top_command_input:disabled,
QLineEdit#command_input:disabled {{
    color: {t.TEXT_FAINT};
}}

QLabel#top_command_hint {{
    color: {t.TEXT_FAINT};
    font-size: {t.FONT_SIZE_CAPTION}px;
}}

QLabel#system_label {{
    color: {t.TEXT_SECONDARY};
    font-size: {t.FONT_SIZE_SMALL}px;
    font-weight: 600;
}}

QLabel#system_value {{
    color: {t.TEXT_STRONG};
    font-size: 13px;
    font-weight: 600;
}}

QLabel#system_note,
QLabel#activity_empty {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
    padding: 4px 2px;
}}

QProgressBar[level="high"]::chunk {{
    background: {t.DANGER};
}}

QLabel#activity_meta {{
    color: {t.TEXT_FAINT};
    font-size: {t.FONT_SIZE_CAPTION}px;
}}

/* =========================================================
   COMPACT SIDEBAR
   ========================================================= */

QScrollArea#sidebar_scroll,
QWidget#sidebar_viewport,
QWidget#sidebar_brand,
QWidget#recents_header,
QWidget#sidebar_body,
QWidget#sidebar_group,
SlideSection {{
    background: transparent;
    border: none;
}}

NavRow,
ChatNavRow {{
    font-size: 15px;
}}

NavRow#show_all_row {{
    font-size: 13px;
}}

SectionToggle {{
    font-size: {t.FONT_SIZE_SMALL}px;
}}

QLabel#recents_empty {{
    color: {t.TEXT_MUTED};
    font-size: {t.FONT_SIZE_SMALL}px;
    padding: 8px 16px;
}}

QLineEdit#chat_search {{
    background: transparent;
    color: {t.TEXT};
    border: none;
    padding: 7px 2px;
    font-size: 13px;
    selection-background-color: #B9CEF2;
}}

/* =========================================================
   DIALOGS
   ========================================================= */

QLabel#dialog_title {{
    color: {t.TEXT_STRONG};
    font-size: 18px;
    font-weight: 600;
}}

QLabel#dialog_message {{
    color: {t.TEXT_BODY};
    font-size: {t.FONT_SIZE_BODY}px;
}}

QLabel#dialog_detail {{
    color: {t.TEXT_SECONDARY};
    font-size: 13px;
}}

QLineEdit#dialog_input {{
    background: transparent;
    color: {t.TEXT};
    border: none;
    padding: 9px 2px;
    font-size: {t.FONT_SIZE_BODY}px;
    selection-background-color: #B9CEF2;
}}
"""


def apply_light_palette(app) -> None:
    """Pin Qt to Chui-Mui's light palette.

    Without this, anything Qt draws natively (dialogs, menus, scrollbars)
    follows the OS theme: under Windows dark mode that meant a dark
    background behind the app's dark text. Fusion + an explicit palette
    keeps every native widget light and readable.
    """
    if app is None:
        return

    app.setStyle("Fusion")

    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.SURFACE,
        QPalette.ColorRole.WindowText: t.TEXT,
        QPalette.ColorRole.Base: "#FFFFFF",
        QPalette.ColorRole.AlternateBase: t.SURFACE_INSET,
        QPalette.ColorRole.Text: t.TEXT,
        QPalette.ColorRole.PlaceholderText: t.TEXT_MUTED,
        QPalette.ColorRole.Button: t.SURFACE,
        QPalette.ColorRole.ButtonText: t.TEXT,
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Highlight: t.PRIMARY,
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.ToolTipBase: t.TEXT_STRONG,
        QPalette.ColorRole.ToolTipText: "#FFFFFF",
        QPalette.ColorRole.Link: t.PRIMARY_TEXT,
        QPalette.ColorRole.Light: "#FFFFFF",
        QPalette.ColorRole.Midlight: t.SURFACE_HOVER,
        QPalette.ColorRole.Mid: "#C3D2E6",
        QPalette.ColorRole.Dark: "#A9BDD8",
        QPalette.ColorRole.Shadow: "#7A8BA3",
    }

    for role, color in roles.items():
        palette.setColor(role, QColor(color))

    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.TEXT_FAINT))

    app.setPalette(palette)
