"""Shared Figma tokens and the single application style sheet."""
from pathlib import Path
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication
from gui.dialogs import RussianDialogs

ROOT = Path(__file__).resolve().parents[1]
COLORS = {
    'surface': '#F9F9FA', 'field': '#FFFFFF', 'side': '#EDECF1',
    'chrome': '#E8E6EC', 'ink': '#29282E', 'muted': '#67616F',
    'line': '#D5D3DA', 'action': '#654358', 'selected': '#E4DFEA',
    'hover': '#F0EDF4', 'focus': '#795B89', 'bestBg': '#F3EBD7',
    'best': '#795C28', 'error': '#A33B49', 'disabled': '#E4E1E7',
    'disabledText': '#837C8B', 'tableHead': '#ECEAF0',
    'manual': '#EFEDF2', 'result': '#F0EDF4',
}

def apply_theme(window):
    app = QApplication.instance()
    if not app.property('householdThemeLoaded'):
        app.russianDialogs = RussianDialogs(app)
        QFontDatabase.addApplicationFont(str(ROOT / 'assets/fonts/GolosText.ttf'))
        app.setProperty('householdThemeLoaded', True)
    font = QFont('Golos Text')
    font.setPixelSize(13)
    window.setFont(font)
    sheet = (ROOT / 'styles/theme.qss').read_text(encoding='utf-8')
    for name in sorted(COLORS, key=len, reverse=True):
        sheet = sheet.replace('@' + name, COLORS[name])
    window.setStyleSheet(sheet)

def set_role(widget, role):
    widget.setProperty('role', role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)

def mark_error(widget, error):
    widget.setProperty('error', bool(error))
    widget.style().unpolish(widget)
    widget.style().polish(widget)
