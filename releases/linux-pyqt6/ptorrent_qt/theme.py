"""The four themes of the web face, with its exact palette (``releases/web/site/css/ptorrent.css``): Red & Blue (default), Darker Blue, Darker Red, Light.
Colours are contrast-checked in tests (text on every background at least 4.5:1)."""

RED_BLUE = {"bg": "#06063f", "panel": "#0b0b66", "raised": "#12127f", "text": "#f4f4ff", "muted": "#c0c0f5", "border": "#ff0000", "accent": "#ff5252", "sel": "#1010ff",
            "ok": "#7ad37a", "warn": "#f2c14e", "bad": "#ff8f8f", "tint_run": "#ff7a90", "tint_done": "#6db7ff", "tint_missing": "#ff3b3b"}
DARKER_BLUE = {"bg": "#00001a", "panel": "#030333", "raised": "#07074d", "text": "#e8e8ff", "muted": "#a9a9f0", "border": "#4d4dff", "accent": "#7a8cff", "sel": "#0a0a8c",
               "ok": "#7ad37a", "warn": "#f2c14e", "bad": "#ff9a9a", "tint_run": "#7a8cff", "tint_done": "#6db7ff", "tint_missing": "#ff3b3b"}
DARKER_RED = {"bg": "#1a0000", "panel": "#330303", "raised": "#4d0707", "text": "#ffe8e8", "muted": "#f0a9a9", "border": "#ff3a3a", "accent": "#ff8a8a", "sel": "#8c0a0a",
              "ok": "#7ad37a", "warn": "#f2c14e", "bad": "#ffb0b0", "tint_run": "#ff7a90", "tint_done": "#ff8a8a", "tint_missing": "#ff3b3b"}
LIGHT = {"bg": "#eef2f8", "panel": "#ffffff", "raised": "#f4f7fc", "text": "#0b1d3a", "muted": "#4d6180", "border": "#c9d5e8", "accent": "#0a6fb3", "sel": "#cfe3ff",
         "ok": "#2e7d32", "warn": "#a66b00", "bad": "#b3261e", "tint_run": "#ff7a90", "tint_done": "#6db7ff", "tint_missing": "#ff3b3b"}
THEMES = {"red-blue": RED_BLUE, "darker-blue": DARKER_BLUE, "darker-red": DARKER_RED, "light": LIGHT}


def lum(h):
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def stylesheet(t):
    return f"""
QWidget {{ background: {t['bg']}; color: {t['text']}; }}
QLabel {{ background: transparent; }}
QGroupBox {{ border: 1px solid {t['border']}; margin-top: 10px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {t['accent']}; }}
QListWidget, QTableWidget, QTextEdit, QTextBrowser, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {{ background: {t['panel']}; border: 1px solid {t['border']}; selection-background-color: {t['sel']}; selection-color: {t['text']}; }}
QHeaderView::section {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 3px; }}
QPushButton, QToolButton {{ background: {t['raised']}; border: 1px solid {t['border']}; padding: 4px 10px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t['accent']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton:checked {{ background: {t['sel']}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {t['sel']}; color: {t['text']}; }}
QTabBar::tab {{ background: {t['raised']}; border: 1px solid {t['border']}; padding: 4px 12px; }}
QTabBar::tab:selected {{ background: {t['sel']}; }}
QProgressBar {{ border: 1px solid {t['border']}; text-align: center; background: {t['bg']}; }}
QProgressBar::chunk {{ background: {t['accent']}; }}
QStatusBar, QMenuBar {{ background: {t['panel']}; }}
QMenuBar::item:selected {{ background: {t['sel']}; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border']}; }}
QMenu::item:selected {{ background: {t['sel']}; }}
QMenu::item:disabled {{ color: {t['muted']}; }}
QScrollArea {{ border: none; }}
"""
