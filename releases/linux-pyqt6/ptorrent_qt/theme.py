"""Red & Blue theme (Cody's palette): blue backgrounds, red borders, red accent. Light theme kept. Colours are contrast-checked in tests."""

RED_BLUE = {"bg": "#06063f", "panel": "#0b0b66", "raised": "#12127f", "border": "#ff0000", "accent": "#ff5252",
            "text": "#ffffff", "muted": "#c8c8ff", "sel": "#1010ff", "tint_run": "#ff7a90", "tint_done": "#6db7ff", "tint_missing": "#ff3b3b"}
LIGHT = {"bg": "#f4f4fb", "panel": "#e6e6f5", "raised": "#d8d8ee", "border": "#0000ff", "accent": "#c40000",
         "text": "#101018", "muted": "#404060", "sel": "#9ab0ff", "tint_run": "#ff9aaa", "tint_done": "#9cc8ff", "tint_missing": "#ff6b6b"}
THEMES = {"red-blue": RED_BLUE, "light": LIGHT}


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
QFrame#side, QListWidget, QTableWidget, QTextEdit, QPlainTextEdit, QLineEdit, QComboBox {{ background: {t['panel']}; border: 1px solid {t['border']}; }}
QHeaderView::section {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 3px; }}
QPushButton, QToolButton {{ background: {t['raised']}; border: 1px solid {t['border']}; padding: 4px 10px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t['accent']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {t['sel']}; color: {t['text']}; }}
QProgressBar {{ border: 1px solid {t['border']}; text-align: center; background: {t['bg']}; }}
QProgressBar::chunk {{ background: {t['accent']}; }}
QStatusBar {{ background: {t['panel']}; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border']}; }}
QMenu::item:selected {{ background: {t['sel']}; }}
QMenu::item:disabled {{ color: {t['muted']}; }}
"""
