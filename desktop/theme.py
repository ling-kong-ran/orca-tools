"""MCP Harbor desktop visual system."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

STYLE = """
QWidget { background:#0f1115; color:#e6eaf2; font-size:13px; selection-background-color:#18625d; selection-color:white }
QLabel { background:transparent; }
QFrame#side { background:#13161c; border-right:1px solid #262d3b }
QFrame#card { background:#181c24; border:1px solid #292f3c; border-radius:10px }
QLabel#foot { color:#8b95a7; font-size:12px }
QLabel#brand { font-size:18px; font-weight:700 }
QLabel#title {font-size:23px; font-weight:700}
QLabel#muted { color:#a2adbf; font-size:13px }
QLabel#metric { font-size:17px; font-weight:600 }
QLabel#accent { color:#5ce1d1; font-weight:600 }
QLabel#status { background:#13161c; color:#a3b0c3; padding:8px 12px; border:1px solid #262d3b; border-radius:6px; font-size:12px }
QLabel#status[error="true"] {background:#311e22;color:#ffaca2;border-color:#4f2d33}
QPushButton { padding:8px 14px; background:#202630; border:1px solid #343e4c; border-radius:6px; font-weight:500 }
QPushButton:hover { background:#2a333f; border-color:#465467 }
QPushButton#primary {background:#2dd4bf;color:#061a18;border-color:#2dd4bf;font-weight:700}
QPushButton#primary:hover {background:#5eead4}
QPushButton:disabled,QPushButton#primary:disabled {background:#202630;color:#788597;border-color:#2b3341}
#side QPushButton { color:#a3aec0; background:transparent; text-align:left; padding:11px 14px; border:0; border-left:2px solid transparent }
#side QPushButton:checked {background:#1a2b2e;color:#54e3ce;border-left-color:#2dd4bf;font-weight:600}
#side QPushButton:hover {background:#1f2931}
QLineEdit,QPlainTextEdit,QSpinBox,QComboBox,QTableWidget {background:#101319;border:1px solid #313947;
 padding:8px 10px; border-radius:6px }
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus { border-color:#2dd4bf }
QComboBox QAbstractItemView { background:#202630; padding:4px; outline:none }
QTableWidget {gridline-color:#262d3b;padding:0;background:#181c24}
QHeaderView::section { background:#202630; border:0; color:#9eabbe; padding:8px; text-align:left }
QScrollBar:vertical { background:#14181f; width:8px }
QScrollBar::handle:vertical { background:#3d495b;min-height:24px;border-radius:4px }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0 }
QMessageBox QLabel { min-width:320px }
"""

PATHS = {
    'server':'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h1M7 17.5h1"/>',
    'shield':'<path d="M12 2 3.5 5.5v6q0 6 8.5 10.5 8.5-4.5 8.5-10.5v-6Z M8 12l3 3 5-6"/>',
    'rocket':'<path d="M8 13q4-10 13-10 0 9-10 13zM11 8H6l-3 5h5m8 0v5l-5 3v-5M7 17l-4 4"/><circle cx="15.5" cy="8.5" r="1.4"/>',
    'plugin':'<path d="M4 4h6a2.5 2.5 0 1 1 5 0h5v6a2.5 2.5 0 1 0 0 5v5h-6a2.5 2.5 0 1 0-5 0H4v-5a2.5 2.5 0 1 1 0-5Z"/>',
    'plug':'<path d="M8 8V3m8 5V3M5 8h14v3a7 7 0 0 1-14 0zM12 18v4M3 8h18"/>',
    'pulse':'<path d="M2 12h5l3-9 4 18 3-9h5"/>',
    'tools':'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 17.5h7M17.5 14v7"/>',
    'bytes':'<path d="M4 4v16h17M9 15v-4m5 4V6m5 9v-6"/>',
}


def glyph(name, color='#93a2bb'):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7">'
           + PATHS[name] + '</svg>')
    renderer = QSvgRenderer(svg.encode())
    pix = QPixmap(72, 72)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    return QIcon(pix)
