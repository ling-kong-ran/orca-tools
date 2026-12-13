"""MCP Harbor desktop visual system."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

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
