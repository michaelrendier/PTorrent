"""The one place this face names Qt widgets.

Standalone, the P-names are the real PyQt6 classes. Run by PtolemyDesktop (``Pharos.PGui`` already imported, or
``PTORRENT_USE_PGUI=1`` with PtolemyDesktop on ``sys.path``) they are PGui's own classes, so the face can be opened as a
``PWindow`` in the Pharos scene with no change to PTorrent. PTorrent never requires PtolemyDesktop.

Every P-name used is listed in ``WIDGETS``. ``tests/test_pgui_coverage.py`` checks each one exists in PGui, so a widget added
here must also be added to ``Pharos/PGui.py`` (the shim) in the same change. ``NOT_IN_PGUI`` lists what the running PGui lacks.
"""
import os
import sys

from PyQt6 import QtWidgets as _W
from PyQt6.QtCore import (QBuffer, QByteArray, QIODevice, QObject, QRunnable, QThread, QThreadPool, QTimer, Qt, QUrl, pyqtSignal)  # noqa: F401  (core, not widgets)
from PyQt6.QtWidgets import QLineEdit as _QLE
ECHO_HIDDEN = _QLE.EchoMode.Password
from PyQt6.QtGui import QAction, QKeySequence, QShortcut, QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPalette, QPixmap  # noqa: F401

WIDGETS = {  # P-name -> Qt class name
    "PMainWindow": "QMainWindow", "PWidget": "QWidget", "PButton": "QPushButton", "PLineEdit": "QLineEdit",
    "PLabel": "QLabel", "PComboBox": "QComboBox", "PTabWidget": "QTabWidget", "PTextEdit": "QTextEdit",
    "PListWidget": "QListWidget", "PSplitter": "QSplitter", "PDialog": "QDialog", "PVBoxLayout": "QVBoxLayout",
    "PHBoxLayout": "QHBoxLayout", "PFormLayout": "QFormLayout", "PFrame": "QFrame", "PFileDialog": "QFileDialog",
    "PMessageBox": "QMessageBox", "PDialogButtonBox": "QDialogButtonBox", "PCheckBox": "QCheckBox",
    "PPlainTextEdit": "QPlainTextEdit", "PStatusBar": "QStatusBar", "PToolBar": "QToolBar", "PGroupBox": "QGroupBox",
    "PRadioButton": "QRadioButton", "PTableWidget": "QTableWidget", "PTableWidgetItem": "QTableWidgetItem", "PHeaderView": "QHeaderView",
    "PAbstractItemView": "QAbstractItemView", "PProgressBar": "QProgressBar", "PStackedWidget": "QStackedWidget",
    "PListWidgetItem": "QListWidgetItem", "PTextBrowser": "QTextBrowser", "PToolButton": "QToolButton",
    "PSizePolicy": "QSizePolicy", "PTreeWidget": "QTreeWidget", "PTreeWidgetItem": "QTreeWidgetItem", "PPlainMenuBar": "QMenuBar",
    "PScrollArea": "QScrollArea", "PSpinBox": "QSpinBox", "PSlider": "QSlider", "PButtonGroup": "QButtonGroup", "PGridLayout": "QGridLayout", "PMenu": "QMenu", "PApplication": "QApplication", "PSystemTrayIcon": "QSystemTrayIcon", "PInputDialog": "QInputDialog",
}


def _pgui():
    if "Pharos.PGui" in sys.modules:
        return sys.modules["Pharos.PGui"]
    if os.environ.get("PTORRENT_USE_PGUI") == "1":
        try:
            from Pharos import PGui
            return PGui
        except ImportError as ex:
            print(f"PTORRENT_USE_PGUI=1 but Pharos.PGui is not importable ({ex}); using PyQt6 directly", file=sys.stderr)
    return None


PGUI = _pgui()
NOT_IN_PGUI = []
for _p, _q in WIDGETS.items():
    if PGUI is not None and hasattr(PGUI, _p):
        globals()[_p] = getattr(PGUI, _p)
    else:
        globals()[_p] = getattr(_W, _q)
        if PGUI is not None:
            NOT_IN_PGUI.append(_p)
if NOT_IN_PGUI:
    print("PGui lacks " + ", ".join(NOT_IN_PGUI) + ": falling back to PyQt6 for these", file=sys.stderr)
