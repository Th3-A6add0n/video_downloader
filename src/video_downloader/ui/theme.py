"""
Modern theming: Fusion base palettes plus a full QSS stylesheet.

Exposes semantic color constants (ACCENT, SUCCESS, DANGER, ...) that other
UI modules can import so colors stay consistent between QSS and inline
styles.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

# --------------------------------------------------------------------------- #
# Semantic colors (updated by apply_theme)
# --------------------------------------------------------------------------- #

ACCENT = "#5b6cf0"
ACCENT_HOVER = "#4a5ce8"
SUCCESS = "#22c55e"
DANGER = "#ef4444"
WARNING = "#f59e0b"
MUTED = "#6b7280"
SURFACE = "#ffffff"
BORDER = "#e3e5ea"


def _apply_palette_colors(mode: str) -> None:
    global ACCENT, ACCENT_HOVER, SUCCESS, DANGER, WARNING, MUTED, SURFACE, BORDER
    if mode == "dark":
        ACCENT = "#818cf8"
        ACCENT_HOVER = "#93a1ff"
        SUCCESS = "#4ade80"
        DANGER = "#f87171"
        WARNING = "#fbbf24"
        MUTED = "#9a9aa5"
        SURFACE = "#26272e"
        BORDER = "#33343d"
    else:
        ACCENT = "#5b6cf0"
        ACCENT_HOVER = "#4a5ce8"
        SUCCESS = "#16a34a"
        DANGER = "#dc2626"
        WARNING = "#d97706"
        MUTED = "#6b7280"
        SURFACE = "#ffffff"
        BORDER = "#e3e5ea"


def _qss(mode: str) -> str:
    dark = mode == "dark"
    window = "#1e1f26" if dark else "#f6f7f9"
    surface = SURFACE
    surface2 = "#2e2f38" if dark else "#eef0f3"
    border = BORDER
    text = "#e7e7ea" if dark else "#1f2126"
    muted = MUTED

    return f"""
    QWidget {{
        color: {text};
    }}

    /* ---------- toolbar ---------- */
    QToolBar {{
        background: {window};
        border-bottom: 1px solid {border};
        spacing: 6px;
        padding: 6px 10px;
    }}
    QToolBar QToolButton {{
        background: transparent;
        border: none;
        border-radius: 8px;
        padding: 6px 12px;
        color: {text};
    }}
    QToolBar QToolButton:hover {{
        background: {surface2};
    }}
    QToolBar QToolButton:pressed {{
        background: {border};
    }}

    /* ---------- cards ---------- */
    QFrame#card {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 12px;
    }}

    /* ---------- buttons ---------- */
    QPushButton {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 7px 16px;
        color: {text};
    }}
    QPushButton:hover {{
        border-color: {ACCENT};
    }}
    QPushButton:pressed {{
        background: {surface2};
    }}
    QPushButton:disabled {{
        color: {muted};
        border-color: {border};
    }}
    QPushButton#primaryButton {{
        background: {ACCENT};
        border: none;
        color: #ffffff;
        font-weight: 600;
        padding: 9px 22px;
    }}
    QPushButton#primaryButton:hover {{
        background: {ACCENT_HOVER};
    }}
    QPushButton#primaryButton:pressed {{
        background: {ACCENT_HOVER};
    }}
    QPushButton#primaryButton:disabled {{
        background: {surface2};
        color: {muted};
    }}
    QPushButton#dangerButton:hover {{
        border-color: {DANGER};
        color: {DANGER};
    }}

    /* ---------- inputs ---------- */
    QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 6px 10px;
        selection-background-color: {ACCENT};
        selection-color: #ffffff;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
        border-color: {ACCENT};
    }}
    QLineEdit:disabled, QPlainTextEdit:disabled {{
        background: {surface2};
        color: {muted};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 26px;
    }}
    QComboBox QAbstractItemView {{
        background: {surface};
        border: 1px solid {border};
        border-radius: 8px;
        selection-background-color: {ACCENT};
        selection-color: #ffffff;
        padding: 4px;
        outline: none;
    }}

    /* ---------- progress ---------- */
    QProgressBar {{
        background: {surface2};
        border: none;
        border-radius: 5px;
        min-height: 8px;
        max-height: 10px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background: {ACCENT};
        border-radius: 5px;
    }}
    QProgressBar#successBar::chunk {{
        background: {SUCCESS};
    }}
    QProgressBar#errorBar::chunk {{
        background: {DANGER};
    }}

    /* ---------- checkbox ---------- */
    QCheckBox {{
        spacing: 8px;
        background: transparent;
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 5px;
        border: 1px solid {border};
        background: {surface};
    }}
    QCheckBox::indicator:hover {{
        border-color: {ACCENT};
    }}
    QCheckBox::indicator:checked {{
        background: {ACCENT};
        border-color: {ACCENT};
    }}
    QCheckBox::indicator:disabled {{
        background: {surface2};
    }}

    /* ---------- misc ---------- */
    QScrollArea, QScrollArea > QWidget > QWidget {{
        background: transparent;
        border: none;
    }}
    QGroupBox {{
        border: 1px solid {border};
        border-radius: 10px;
        margin-top: 10px;
        padding-top: 8px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 4px;
        color: {muted};
    }}
    QToolTip {{
        background: {surface};
        color: {text};
        border: 1px solid {border};
        border-radius: 6px;
        padding: 6px 8px;
    }}
    QStatusBar {{
        background: {window};
        border-top: 1px solid {border};
        color: {muted};
    }}
    """


def _dark() -> QPalette:
    p = QPalette()
    p.setColor(QPalette.Window, QColor(30, 31, 38))
    p.setColor(QPalette.WindowText, QColor(231, 231, 234))
    p.setColor(QPalette.Base, QColor(38, 39, 46))
    p.setColor(QPalette.AlternateBase, QColor(46, 47, 56))
    p.setColor(QPalette.ToolTipBase, QColor(38, 39, 46))
    p.setColor(QPalette.ToolTipText, QColor(231, 231, 234))
    p.setColor(QPalette.Text, QColor(231, 231, 234))
    p.setColor(QPalette.Button, QColor(38, 39, 46))
    p.setColor(QPalette.ButtonText, QColor(231, 231, 234))
    p.setColor(QPalette.BrightText, QColor(255, 100, 100))
    p.setColor(QPalette.Link, QColor(129, 140, 248))
    p.setColor(QPalette.Highlight, QColor(91, 108, 240))
    p.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.PlaceholderText, QColor(130, 130, 140))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(120, 120, 130))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(120, 120, 130))
    return p


def _light() -> QPalette:
    p = QPalette()
    p.setColor(QPalette.Window, QColor(246, 247, 249))
    p.setColor(QPalette.WindowText, QColor(31, 33, 38))
    p.setColor(QPalette.Base, QColor(255, 255, 255))
    p.setColor(QPalette.AlternateBase, QColor(238, 240, 243))
    p.setColor(QPalette.Text, QColor(31, 33, 38))
    p.setColor(QPalette.Button, QColor(255, 255, 255))
    p.setColor(QPalette.ButtonText, QColor(31, 33, 38))
    p.setColor(QPalette.Link, QColor(91, 108, 240))
    p.setColor(QPalette.Highlight, QColor(91, 108, 240))
    p.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.PlaceholderText, QColor(150, 155, 165))
    return p


def resolve_mode(mode: str) -> str:
    """Normalize a theme value to a concrete "light" or "dark".

    "system" resolves against the OS color scheme; anything unrecognized
    falls back to light. Used by the two-state theme toggle so the app
    always ends up on an explicit light/dark choice.
    """
    if mode == "dark":
        return "dark"
    if mode == "system":
        from PySide6.QtGui import QGuiApplication

        bg = QGuiApplication.styleHints().colorScheme()
        return "dark" if bg.name == "Dark" else "light"
    return "light"


def apply_theme(app: QApplication, mode: str) -> None:
    """Apply Fusion + palette + QSS. `mode` is "light", "dark", or "system"."""
    app.setStyle("Fusion")

    resolved = resolve_mode(mode)

    _apply_palette_colors(resolved)

    if resolved == "dark":
        app.setPalette(_dark())
    else:
        app.setPalette(_light())

    app.setStyleSheet(_qss(resolved))
