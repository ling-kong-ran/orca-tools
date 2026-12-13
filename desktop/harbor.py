"""Native MCP Harbor console. No HTTP management endpoint or browser in this process."""
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QByteArray, QRectF, QSize
from PySide6.QtGui import (
    QFontDatabase, QIcon, QPixmap, QPainter, QPen, QColor,
    QLinearGradient, QRadialGradient, QFont,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QWidget, QFrame, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QAbstractButton, QButtonGroup, QComboBox, QSpinBox, QVBoxLayout, QHBoxLayout,
    QStackedWidget, QScrollArea, QSizePolicy, QFileDialog, QMessageBox,
    QTableWidget, QHeaderView, QTableWidgetItem, QAbstractItemView,
)
import bundle
from orca import Toolkit, OrcaError

sys.path.insert(0, str(bundle.ROOT/'services/mcp-gateway'))
import gateway
import policy
import updates

DEFAULT_SAMPLE_JSON = (
    '{\n'
    '  "status": "ready", "count": 3,\n'
    '  "deviceName": "test-device",\n'
    '  "ip": "192.0.2.1", "dnsServers": ["resolver.example"]\n'
    '}'
)

STYLE = """
QWidget {
    background: #f5f5f7;
    color: #1d1d1f;
    font-size: 13px;
}
QWidget#mainArea, QScrollArea, QWidget#scrollBody {
    background: #f5f5f7;
    border: none;
}
QWidget#insetRow, SegmentedControl { background: transparent; }
QFrame#toolbar {
    background: #f5f5f7;
    border: none;
    border-bottom: 1px solid #e5e5ea;
}
QLabel#pageTitle {
    background: transparent;
    color: #1d1d1f;
    font-size: 19px;
    font-weight: 600;
}
QLabel#brand {
    background: transparent;
    color: #1d1d1f;
    font-size: 15px;
    font-weight: 600;
}
QLabel#foot {
    background: transparent;
    color: #6e6e73;
    font-size: 11px;
}
QLabel#footSub {
    background: transparent;
    color: #86868b;
    font-size: 11px;
}
QLabel#section {
    background: transparent;
    color: #6e6e73;
    font-size: 12px;
    font-weight: 600;
}
QLabel#rowTitle {
    background: transparent;
    color: #1d1d1f;
    font-size: 13px;
    font-weight: 500;
}
QLabel#rowSub, QLabel#muted {
    background: transparent;
    color: #6e6e73;
    font-size: 12px;
}
QLabel#rowValue {
    background: transparent;
    color: #515154;
    font-size: 13px;
}
QLabel#title {
    background: transparent;
    color: #1d1d1f;
    font-size: 17px;
    font-weight: 600;
}
QLabel#accent {
    background: transparent;
    color: #007aff;
    font-size: 12px;
    font-weight: 600;
}
QLabel#counts {
    background: transparent;
    color: #6e6e73;
    font-size: 12px;
}
QLabel#paneHead {
    background: #fafafa;
    color: #6e6e73;
    font-size: 12px;
    font-weight: 600;
    padding: 7px 12px;
    border-bottom: 1px solid #ececef;
}
QLabel#emptyHint {
    background: transparent;
    color: #86868b;
    font-size: 13px;
    padding: 20px 16px;
}
QLabel#status {
    background: #eaeaf0;
    color: #3a3a3c;
    border: 1px solid #dedee5;
    border-radius: 8px;
    padding: 7px 12px;
    font-size: 12px;
}
QLabel#status[error="true"] {
    background: #fdf0ef;
    color: #b42318;
    border: 1px solid #f5c6c2;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #e5e5ea;
    border-radius: 10px;
}
QFrame#hairline {
    background: #ececef;
    border: none;
    max-height: 1px;
    min-height: 1px;
}
QFrame#vHairline {
    background: #ececef;
    border: none;
    max-width: 1px;
    min-width: 1px;
}
QFrame#sideDivider {
    background: rgba(0, 0, 0, 0.08);
    border: none;
    max-height: 1px;
    min-height: 1px;
}
QFrame#searchBox {
    background: rgba(0, 0, 0, 0.055);
    border: 1px solid rgba(0, 0, 0, 0.07);
    border-radius: 7px;
}
QLineEdit#searchInput {
    background: transparent;
    border: none;
    padding: 2px 4px;
    color: #1d1d1f;
    font-size: 13px;
    selection-background-color: #007aff;
    selection-color: #ffffff;
}
QPushButton#navBtn {
    background: transparent;
    color: #1d1d1f;
    border: none;
    border-radius: 7px;
    text-align: left;
    padding: 6px 10px;
    font-size: 13px;
    font-weight: 500;
}
QPushButton#navBtn:hover {
    background: rgba(0, 0, 0, 0.055);
}
QPushButton#navBtn:checked {
    background: #007aff;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#navBtn:disabled {
    color: #9a9aa0;
}
QPushButton#navBtn:checked:disabled {
    background: #7bb8ff;
    color: #ffffff;
}
QPushButton {
    background: #ffffff;
    color: #1d1d1f;
    border: 1px solid #d2d2d7;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 13px;
    font-weight: 500;
}
QPushButton:hover {
    background: #f5f5f7;
    border-color: #c2c2c8;
}
QPushButton:pressed {
    background: #ebebef;
}
QPushButton:disabled {
    background: #f5f5f7;
    color: #a1a1a6;
    border-color: #e5e5ea;
}
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1d8cff, stop:1 #0070f3);
    color: #ffffff;
    border: 1px solid #0066dc;
    font-weight: 600;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0f7ef7, stop:1 #0060d6);
}
QPushButton#primary:pressed {
    background: #0055bf;
}
QPushButton#primary:disabled {
    background: #d5e6fb;
    color: #ffffff;
    border-color: #c7defa;
}
QPushButton#toolbarBtn {
    background: #ffffff;
    color: #1d1d1f;
    border: 1px solid #d8d8de;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#toolbarBtn:hover {
    background: #efefef;
}
QPushButton#toolbarBtn:disabled {
    background: #f5f5f7;
    color: #a1a1a6;
    border-color: #e5e5ea;
}
QPushButton#tableBtn {
    background: #f5f5f7;
    color: #1d1d1f;
    border: 1px solid #dadadf;
    border-radius: 6px;
    padding: 3px 12px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#tableBtn:hover {
    background: #ebebf0;
    border-color: #c7c7ce;
}
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background: #ffffff;
    color: #1d1d1f;
    border: 1px solid #d2d2d7;
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 13px;
    selection-background-color: #007aff;
    selection-color: #ffffff;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #007aff;
}
QPlainTextEdit#codePane {
    background: #ffffff;
    color: #1d1d1f;
    border: none;
    border-radius: 0px;
    padding: 10px 12px;
    font-size: 12px;
}
QPlainTextEdit#codePaneReadOnly {
    background: #fcfcfd;
    color: #1d1d1f;
    border: none;
    border-radius: 0px;
    padding: 10px 12px;
    font-size: 12px;
}
QComboBox {
    padding: 4px 26px 4px 10px;
    min-height: 20px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #ececef;
    background: #f7f7f9;
    border-top-right-radius: 5px;
    border-bottom-right-radius: 5px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    color: #1d1d1f;
    border: 1px solid #d2d2d7;
    border-radius: 6px;
    padding: 3px;
    selection-background-color: #007aff;
    selection-color: #ffffff;
    outline: 0;
}
QSpinBox {
    padding: 4px 8px;
    min-height: 20px;
}
QTableWidget {
    background: #ffffff;
    color: #1d1d1f;
    border: none;
    gridline-color: #ececef;
    outline: 0;
    font-size: 13px;
}
QTableWidget::item {
    padding: 0px;
    border: none;
    color: #1d1d1f;
}
QHeaderView::section {
    background: #fafafa;
    color: #6e6e73;
    border: none;
    border-bottom: 1px solid #e5e5ea;
    padding: 7px 12px;
    font-size: 12px;
    font-weight: 600;
    text-align: left;
}
QFrame#segTrack {
    background: #ebebef;
    border: 1px solid #e0e0e6;
    border-radius: 7px;
}
QPushButton#segBtn {
    background: transparent;
    color: #48484a;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#segBtn:hover {
    color: #1d1d1f;
}
QPushButton#segBtn:checked {
    background: #ffffff;
    color: #1d1d1f;
    border: 1px solid #d4d4dc;
    font-weight: 600;
}
QPushButton#segBtn[accent="blue"]:checked {
    background: #ffffff;
    color: #0066d6;
    border: 1px solid #b9d7fc;
}
QPushButton#segBtn[accent="amber"]:checked {
    background: #ffffff;
    color: #c25500;
    border: 1px solid #f2cba8;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px 1px;
}
QScrollBar::handle:vertical {
    background: rgba(0, 0, 0, 0.22);
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(0, 0, 0, 0.34);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 1px 2px;
}
QScrollBar::handle:horizontal {
    background: rgba(0, 0, 0, 0.22);
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QMessageBox {
    background: #f5f5f7;
    color: #1d1d1f;
}
QMessageBox QLabel {
    background: transparent;
    color: #1d1d1f;
    font-size: 13px;
}
QMessageBox QPushButton {
    min-width: 72px;
}
"""


def _squircle_svg(top_color, mid_color, bot_color, glyph_markup, stroke_tint='#000000'):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0.18" y2="1">
      <stop offset="0%" stop-color="{top_color}"/>
      <stop offset="52%" stop-color="{mid_color}"/>
      <stop offset="100%" stop-color="{bot_color}"/>
    </linearGradient>
    <linearGradient id="gloss" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.46"/>
      <stop offset="55%" stop-color="#ffffff" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.0"/>
    </linearGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.62"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.08"/>
    </linearGradient>
  </defs>
  <rect x="4" y="6.5" width="56" height="55" rx="14.5" ry="14.5" fill="#000000" fill-opacity="0.14"/>
  <rect x="4" y="5" width="56" height="55" rx="14.5" ry="14.5" fill="#000000" fill-opacity="0.09"/>
  <rect x="4" y="3" width="56" height="56" rx="14.5" ry="14.5" fill="url(#bg)"/>
  <rect x="5" y="4" width="54" height="27" rx="13" ry="13" fill="url(#gloss)"/>
  <rect x="4.5" y="3.5" width="55" height="55" rx="14" ry="14" fill="none" stroke="{stroke_tint}" stroke-opacity="0.14" stroke-width="1"/>
  <rect x="5.5" y="4.5" width="53" height="53" rx="13" ry="13" fill="none" stroke="url(#rim)" stroke-width="1.2"/>
  <g transform="translate(0, 1.4)" opacity="0.22" fill="#000000" stroke="#000000">
    {glyph_markup}
  </g>
  <g fill="#ffffff" stroke="#ffffff">
    {glyph_markup}
  </g>
</svg>"""


ICON_SVGS = {
    'app': _squircle_svg(
        '#47c3ff', '#0f7eff', '#4e46e5',
        '<rect x="14" y="21" width="13" height="20" rx="4.5" stroke="none"/>'
        '<rect x="37" y="21" width="13" height="20" rx="4.5" stroke="none"/>'
        '<rect x="23" y="27.5" width="18" height="7" rx="3.5" stroke="none"/>'
        '<circle cx="20.5" cy="27.5" r="2.2" fill="#2779f6" stroke="none"/>'
        '<circle cx="43.5" cy="34.5" r="2.2" fill="#3b56eb" stroke="none"/>'
        '<rect x="28.5" y="15" width="7" height="7" rx="3.5" stroke="none"/>'
        '<rect x="28.5" y="40" width="7" height="7" rx="3.5" stroke="none"/>'
    ),
    'tools': _squircle_svg(
        '#5ac8fa', '#0a84ff', '#0056d6',
        '<rect x="15" y="20.5" width="34" height="5.2" rx="2.6" opacity="0.52" stroke="none"/>'
        '<rect x="15" y="20.5" width="21" height="5.2" rx="2.6" stroke="none"/>'
        '<circle cx="38" cy="23.1" r="6.2" stroke="none"/>'
        '<rect x="15" y="36.3" width="34" height="5.2" rx="2.6" opacity="0.52" stroke="none"/>'
        '<rect x="26" y="36.3" width="23" height="5.2" rx="2.6" stroke="none"/>'
        '<circle cx="26" cy="38.9" r="6.2" stroke="none"/>'
    ),
    'preview': _squircle_svg(
        '#cb7cff', '#8e44f7', '#5d26c9',
        '<path d="M32 13 L48 19.5 V31.5 C48 41.2 41.3 48.2 32 51.5 C22.7 48.2 16 41.2 16 31.5 V19.5 Z" stroke="none"/>'
        '<rect x="22" y="26.5" width="20" height="4.2" rx="2.1" fill="#7736e0" stroke="none"/>'
        '<rect x="25" y="34" width="14" height="4.2" rx="2.1" fill="#7736e0" stroke="none"/>'
    ),
    'deploy': _squircle_svg(
        '#ffb340', '#ff6f1e', '#dd3f13',
        '<path d="M22 44 H44 C48.4 44 51.5 40.8 51.5 36.8 C51.5 33.2 48.9 30.3 45.4 29.8 '
        'C44.6 23.6 39.4 19 33 19 C27.2 19 22.4 22.9 21.1 28.2 C16.8 28.8 13.5 32.3 13.5 36.6 '
        'C13.5 40.9 17.1 44 22 44 Z" opacity="0.92" stroke="none"/>'
        '<path d="M32 25 L39 32.2 H34.6 V40.5 H29.4 V32.2 H25 Z" fill="#e85317" stroke="none"/>'
    ),
    'orca': _squircle_svg(
        '#57e389', '#28cd41', '#12983b',
        '<rect x="16" y="16" width="14" height="14" rx="4" stroke="none"/>'
        '<rect x="34" y="16" width="14" height="14" rx="4" opacity="0.78" stroke="none"/>'
        '<rect x="16" y="34" width="14" height="14" rx="4" opacity="0.78" stroke="none"/>'
        '<rect x="34" y="34" width="14" height="14" rx="4" stroke="none"/>'
        '<circle cx="32" cy="32" r="5" fill="#1cb040" stroke="none"/>'
        '<circle cx="32" cy="32" r="2.6" stroke="none"/>'
    ),
    'stdio': _squircle_svg(
        '#52c7f5', '#1d8ce0', '#1263b5',
        '<path d="M18 22 L29 31 L18 40" fill="none" stroke-width="5.2" stroke-linecap="round" stroke-linejoin="round"/>'
        '<line x1="33" y1="40" x2="46" y2="40" stroke-width="5.2" stroke-linecap="round"/>'
    ),
    'args': _squircle_svg(
        '#8c89ff', '#5e5ce6', '#3d3ab8',
        '<circle cx="19.5" cy="22" r="3" stroke="none"/>'
        '<rect x="26" y="19.5" width="21" height="5" rx="2.5" stroke="none"/>'
        '<circle cx="19.5" cy="32" r="3" stroke="none"/>'
        '<rect x="26" y="29.5" width="17" height="5" rx="2.5" stroke="none"/>'
        '<circle cx="19.5" cy="42" r="3" stroke="none"/>'
        '<rect x="26" y="39.5" width="21" height="5" rx="2.5" stroke="none"/>'
    ),
    'budget': _squircle_svg(
        '#ffc44d', '#f58216', '#d65a00',
        '<path d="M17 40 A16 16 0 1 1 47 40" fill="none" stroke-width="5.2" stroke-linecap="round"/>'
        '<line x1="32" y1="36" x2="41.5" y2="25.5" stroke-width="4.6" stroke-linecap="round"/>'
        '<circle cx="32" cy="36" r="4.2" stroke="none"/>'
    ),
    'network': _squircle_svg(
        '#4fd1ff', '#0a84ff', '#005bc5',
        '<line x1="32" y1="19" x2="19.5" y2="41" stroke-width="3.6" opacity="0.8"/>'
        '<line x1="32" y1="19" x2="44.5" y2="41" stroke-width="3.6" opacity="0.8"/>'
        '<line x1="19.5" y1="41" x2="44.5" y2="41" stroke-width="3.6" opacity="0.8"/>'
        '<circle cx="32" cy="19" r="5.5" stroke="none"/>'
        '<circle cx="19.5" cy="41" r="5.5" stroke="none"/>'
        '<circle cx="44.5" cy="41" r="5.5" stroke="none"/>'
    ),
    'user': _squircle_svg(
        '#47dbb9', '#1bb896', '#0d8d73',
        '<circle cx="32" cy="23" r="8" stroke="none"/>'
        '<path d="M17 46 C17 37.8 23.7 33.5 32 33.5 C40.3 33.5 47 37.8 47 46 Z" stroke="none"/>'
    ),
    'ssh': _squircle_svg(
        '#ff8f52', '#f25730', '#c73218',
        '<circle cx="24.5" cy="31.5" r="8.5" fill="none" stroke-width="5"/>'
        '<line x1="33" y1="31.5" x2="48.5" y2="31.5" stroke-width="5" stroke-linecap="round"/>'
        '<line x1="42" y1="31.5" x2="42" y2="39" stroke-width="4.6" stroke-linecap="round"/>'
        '<line x1="47.5" y1="31.5" x2="47.5" y2="37.5" stroke-width="4.6" stroke-linecap="round"/>'
    ),
    'search': """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
  <circle cx="10.5" cy="10.5" r="6.2" fill="none" stroke="#6e6e73" stroke-width="2.1"/>
  <line x1="15.2" y1="15.2" x2="20" y2="20" stroke="#6e6e73" stroke-width="2.2" stroke-linecap="round"/>
</svg>""",
    'refresh': """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
  <path d="M19.2 12 A7.2 7.2 0 1 1 17.1 6.9" fill="none" stroke="#3a3a3c" stroke-width="2" stroke-linecap="round"/>
  <path d="M17.2 3.8 V7.5 H13.5" fill="none" stroke="#3a3a3c" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
</svg>""",
    'tool_dot': """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
  <defs>
    <linearGradient id="td" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#48b8ff"/>
      <stop offset="100%" stop-color="#007aff"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="20" height="20" rx="6" ry="6" fill="url(#td)"/>
  <circle cx="9.2" cy="12" r="2.2" fill="#ffffff"/>
  <rect x="13" y="10.4" width="5.2" height="3.2" rx="1.6" fill="#ffffff"/>
</svg>""",
}

_PIXMAP_CACHE = {}


def svg_pixmap(name, size):
    key = (name, size)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    renderer = QSvgRenderer(QByteArray(ICON_SVGS[name].encode('utf-8')))
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.GlobalColor.transparent)
    pix.setDevicePixelRatio(2.0)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    _PIXMAP_CACHE[key] = pix
    return pix


def svg_icon(name, size=24):
    return QIcon(svg_pixmap(name, size))


def icon():
    return svg_icon('app', 64)


def icon_badge(name, size=24):
    lbl = QLabel()
    lbl.setFixedSize(size, size)
    lbl.setPixmap(svg_pixmap(name, size))
    lbl.setStyleSheet('background: transparent; border: none;')
    return lbl


def label(text, role='muted', wrap=False):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setObjectName(role)
    if wrap:
        item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    return item


def button(title, action, primary=False, role=None):
    item = QPushButton(title)
    item.clicked.connect(lambda _=False: action())
    if primary:
        item.setObjectName('primary')
    elif role:
        item.setObjectName(role)
    return item


def row(*widgets, spacing=8, margins=(0, 0, 0, 0)):
    box = QHBoxLayout()
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    for widget in widgets:
        if widget is None:
            box.addStretch()
        else:
            box.addWidget(widget)
    return box


def file_input(field, title):
    def browse():
        filename, _ = QFileDialog.getOpenFileName(field, title)
        if filename:
            field.setText(filename)
    return row(field, button('浏览…', browse))


def hairline(left_inset=0):
    holder = QWidget(objectName='insetRow')
    lay = QHBoxLayout(holder)
    lay.setContentsMargins(left_inset, 0, 0, 0)
    lay.setSpacing(0)
    line = QFrame(objectName='hairline')
    lay.addWidget(line)
    return holder


def make_card():
    card = QFrame(objectName='card')
    lay = QVBoxLayout(card)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    return card, lay


def section_bar(title, right_widget=None):
    box = QHBoxLayout()
    box.setContentsMargins(6, 2, 4, 0)
    box.setSpacing(8)
    box.addWidget(label(title, 'section'))
    box.addStretch()
    if right_widget is not None:
        box.addWidget(right_widget)
    return box


class SidebarFrame(QFrame):
    """Frosted macOS Ventura/Sonoma mist-gray translucent sidebar."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        base = QLinearGradient(0, 0, 0, h)
        base.setColorAt(0.0, QColor('#ececf2'))
        base.setColorAt(0.52, QColor('#e9ebf2'))
        base.setColorAt(1.0, QColor('#eeecec'))
        p.fillRect(0, 0, w, h, base)

        violet = QRadialGradient(w * 0.16, h * 0.12, max(w, h) * 0.52)
        violet.setColorAt(0.0, QColor(194, 182, 232, 72))
        violet.setColorAt(1.0, QColor(194, 182, 232, 0))
        p.fillRect(0, 0, w, h, violet)

        mist_blue = QRadialGradient(w * 0.88, h * 0.44, max(w, h) * 0.50)
        mist_blue.setColorAt(0.0, QColor(172, 206, 240, 74))
        mist_blue.setColorAt(1.0, QColor(172, 206, 240, 0))
        p.fillRect(0, 0, w, h, mist_blue)

        apricot = QRadialGradient(w * 0.24, h * 0.90, max(w, h) * 0.48)
        apricot.setColorAt(0.0, QColor(244, 212, 186, 70))
        apricot.setColorAt(1.0, QColor(244, 212, 186, 0))
        p.fillRect(0, 0, w, h, apricot)

        p.fillRect(0, 0, w, h, QColor(246, 246, 249, 118))
        p.setPen(QPen(QColor('#d5d5dc'), 1))
        p.drawLine(w - 1, 0, w - 1, h)
        p.end()


class ToggleSwitch(QAbstractButton):
    """Apple-style toggle switch bound strictly to real state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(38, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        checked = self.isChecked()
        enabled = self.isEnabled()
        track_rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = track_rect.height() / 2.0

        if checked:
            fill = QColor('#34c759' if enabled else '#a8e6b7')
            border = QColor('#29b34d' if enabled else '#9cd9ab')
        else:
            fill = QColor('#d1d1d6' if enabled else '#e4e4e8')
            border = QColor('#c3c3c9' if enabled else '#dadadf')

        p.setPen(QPen(border, 1.0))
        p.setBrush(fill)
        p.drawRoundedRect(track_rect, radius, radius)

        knob_d = self.height() - 4.0
        knob_x = self.width() - knob_d - 2.0 if checked else 2.0
        knob_y = 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 26))
        p.drawEllipse(QRectF(knob_x, knob_y + 0.9, knob_d, knob_d))
        p.setBrush(QColor('#ffffff'))
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))
        p.end()


class SegmentedControl(QWidget):
    """Apple-style segmented control with QComboBox-compatible currentIndex API."""

    currentIndexChanged = Signal(int)

    def __init__(self, labels, accents=None, margins=(0, 0, 0, 0), parent=None):
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(*margins)
        outer.setSpacing(0)

        track = QFrame(objectName='segTrack')
        inner = QHBoxLayout(track)
        inner.setContentsMargins(2, 2, 2, 2)
        inner.setSpacing(2)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = []
        for idx, text in enumerate(labels):
            btn = QPushButton(text, objectName='segBtn')
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if accents and idx < len(accents) and accents[idx]:
                btn.setProperty('accent', accents[idx])
            self._group.addButton(btn, idx)
            self._buttons.append(btn)
            inner.addWidget(btn)

        if self._buttons:
            self._buttons[0].setChecked(True)
        self._group.idClicked.connect(self.currentIndexChanged.emit)
        outer.addWidget(track)

    def currentIndex(self):
        idx = self._group.checkedId()
        return idx if idx >= 0 else 0

    def setCurrentIndex(self, index):
        if 0 <= index < len(self._buttons):
            was = self.currentIndex()
            self._buttons[index].setChecked(True)
            if index != was:
                self.currentIndexChanged.emit(index)


class Job(QThread):
    done = Signal(object, str)

    def __init__(self, action, error):
        super().__init__()
        self.action, self.error = action, error

    def run(self):
        try:
            self.done.emit(self.action(), '')
        except OrcaError as exc:
            self.done.emit(None, str(exc))
        except Exception:
            self.done.emit(None, self.error)


class Window(QWidget):
    def __init__(self, source, root, smoke=False):
        super().__init__()
        self.root = root
        self.toolkit = Toolkit(source)
        self.job = self.review = None
        self.smoke = smoke
        self.app = gateway.Gateway(SimpleNamespace(tools=[], sample=True), root)
        self.setWindowTitle('MCP Harbor')
        self.setWindowIcon(icon())
        self.resize(1080, 770)
        self.setMinimumSize(860, 620)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = SidebarFrame()
        side.setFixedWidth(236)
        bar = QVBoxLayout(side)
        bar.setContentsMargins(12, 16, 12, 14)
        bar.setSpacing(10)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 4, 2)
        brand_row.setSpacing(10)
        brand_row.addWidget(icon_badge('app', 30))
        brand_row.addWidget(label('MCP Harbor', 'brand'))
        brand_row.addStretch()
        bar.addLayout(brand_row)

        search_frame = QFrame(objectName='searchBox')
        search_frame.setFixedHeight(30)
        search_lay = QHBoxLayout(search_frame)
        search_lay.setContentsMargins(8, 0, 8, 0)
        search_lay.setSpacing(6)
        search_lay.addWidget(icon_badge('search', 14))
        self.search = QLineEdit(objectName='searchInput')
        self.search.setPlaceholderText('搜索设置')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_nav)
        self.search.returnPressed.connect(self.activate_first_nav)
        search_lay.addWidget(self.search, 1)
        bar.addWidget(search_frame)
        bar.addSpacing(4)

        outer.addWidget(side)

        main_area = QWidget(objectName='mainArea')
        content = QVBoxLayout(main_area)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        outer.addWidget(main_area, 1)

        toolbar = QFrame(objectName='toolbar')
        toolbar.setFixedHeight(52)
        tbar = QHBoxLayout(toolbar)
        tbar.setContentsMargins(24, 0, 24, 0)
        tbar.setSpacing(12)
        self.page_title = label('服务与工具', 'pageTitle')
        self.refresh_btn = button('刷新', self.refresh_current, role='toolbarBtn')
        self.refresh_btn.setIcon(svg_icon('refresh', 14))
        self.refresh_btn.setIconSize(QSize(14, 14))
        tbar.addWidget(self.page_title)
        tbar.addStretch()
        tbar.addWidget(self.refresh_btn)
        content.addWidget(toolbar)

        self.stack = QStackedWidget()
        content.addWidget(self.stack, 1)

        status_wrap = QHBoxLayout()
        status_wrap.setContentsMargins(24, 6, 24, 14)
        status_wrap.setSpacing(0)
        self.status = label('本机管理 · 默认关闭所有工具，远程连接仅限 Tailscale。', 'status', wrap=True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status_wrap.addWidget(self.status, 1)
        content.addLayout(status_wrap)

        self._pages = [
            ('服务与工具', 'tools', '服务 工具 权限 stdio 预算 开关 摘要 过滤', self.tools_page),
            ('脱敏预览', 'preview', '脱敏 预览 过滤 摘要 json 字节 隐私', self.preview_page),
            ('一键部署', 'deploy', '部署 vps ssh tailscale 节点 账号 指纹', self.deploy_page),
            ('Orca 插件', 'orca', 'orca 插件 toolkit 安装 升级 cli', self.orca_page),
        ]
        self.nav = []
        nav_box = QVBoxLayout()
        nav_box.setContentsMargins(0, 0, 0, 0)
        nav_box.setSpacing(3)
        for i, (title, icon_name, _kw, build) in enumerate(self._pages):
            nav = button(title, lambda index=i: self.select(index), role='navBtn')
            nav.setCheckable(True)
            nav.setIcon(svg_icon(icon_name, 22))
            nav.setIconSize(QSize(22, 22))
            nav.setFixedHeight(36)
            self.nav.append(nav)
            nav_box.addWidget(nav)

            page = QWidget(objectName='scrollBody')
            layout = QVBoxLayout(page)
            layout.setContentsMargins(24, 16, 24, 8)
            layout.setSpacing(12)
            build(layout)
            self.stack.addWidget(page)
        bar.addLayout(nav_box)

        bar.addStretch()
        bar.addWidget(QFrame(objectName='sideDivider'))
        foot_box = QVBoxLayout()
        foot_box.setContentsMargins(6, 4, 6, 0)
        foot_box.setSpacing(2)
        self.release = label('', 'foot')
        foot_box.addWidget(self.release)
        foot_box.addWidget(label('仅限 Tailscale · IPv4', 'footSub'))
        bar.addLayout(foot_box)

        self.select(0)
        self.stats = QTimer(self)
        self.stats.timeout.connect(self.update_counts)
        self.stats.start(2000)
        self.update_counts()

    def filter_nav(self, text):
        query = text.strip().lower()
        for btn, (title, _icon, kw, _build) in zip(self.nav, self._pages):
            matched = not query or query in title.lower() or query in kw
            btn.setVisible(matched)

    def activate_first_nav(self):
        for i, btn in enumerate(self.nav):
            if btn.isVisible():
                self.select(i)
                return

    def refresh_current(self):
        idx = self.stack.currentIndex()
        if idx == 0:
            self.populate_tools()
            self.update_counts()
            self.note('已刷新本机工具列表与统计状态。')
        elif idx == 1:
            self.preview()
            self.note('已按当前策略重新计算脱敏预览。')
        elif idx == 2:
            self.refresh()
        elif idx == 3:
            self.detect()

    def select(self, index):
        for n, item in enumerate(self.nav):
            item.setChecked(n == index)
        self.stack.setCurrentIndex(index)
        self.page_title.setText(self._pages[index][0])
        if not self.smoke:
            if index == 3:
                self.detect()
            if index == 2:
                self.refresh()

    def note(self, text, error=False):
        self.status.setProperty('error', error)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def start(self, action, callback, progress, error):
        if self.job:
            return
        self.note(progress)
        self.stack.setEnabled(False)
        self.refresh_btn.setEnabled(False)
        for nav in self.nav:
            nav.setEnabled(False)
        self.job = Job(action, error)
        self.callback = callback
        self.job.done.connect(self.finish)
        self.job.start()

    def finish(self, value, error):
        self.job.wait()
        self.job.deleteLater()
        self.job = None
        self.stack.setEnabled(True)
        self.refresh_btn.setEnabled(True)
        for nav in self.nav:
            nav.setEnabled(True)
        if error:
            self.note(error, True)
        else:
            self.callback(value)

    def _setting_row(self, icon_name, title, control, subtitle=None, v_align=Qt.AlignmentFlag.AlignVCenter):
        holder = QWidget(objectName='insetRow')
        box = QHBoxLayout(holder)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(12)

        badge = icon_badge(icon_name, 24)
        box.addWidget(badge, 0, v_align)

        if subtitle:
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(1)
            text_col.addWidget(label(title, 'rowTitle'))
            text_col.addWidget(label(subtitle, 'rowSub'))
            box.addLayout(text_col, 1)
        else:
            lbl = label(title, 'rowTitle')
            lbl.setMinimumWidth(84)
            box.addWidget(lbl, 0, v_align)

        if isinstance(control, QHBoxLayout):
            box.addLayout(control, 1 if not subtitle else 0)
        else:
            box.addWidget(control, 1 if not subtitle else 0)
        return holder

    def tools_page(self, layout):
        layout.addLayout(section_bar('本机 MCP 服务', label('使用当前用户权限启动可信 stdio 服务', 'rowSub')))

        service_card, service_lay = make_card()
        self.program = QLineEdit(placeholderText='可执行文件，例如 python3 或 node')
        self.conn_switch = ToggleSwitch()
        self.conn_switch.clicked.connect(self._on_conn_switch)
        self.connection = button('连接服务', self.connect_service, True)

        prog_controls = row(self.program, button('浏览…', self._browse_program), self.conn_switch, self.connection, spacing=8)
        service_lay.addWidget(self._setting_row('stdio', '服务程序', prog_controls))
        service_lay.addWidget(hairline(50))

        self.args = QPlainTextEdit(placeholderText='每行一个参数，路径包含空格时也无需加引号')
        self.args.setFixedHeight(56)
        service_lay.addWidget(self._setting_row('args', '启动参数', self.args, v_align=Qt.AlignmentFlag.AlignTop))
        layout.addWidget(service_card)

        layout.addLayout(section_bar('工具权限与返回策略', label('默认全部关闭，仅开放必要工具', 'rowSub')))

        tools_card, tools_lay = make_card()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['工具名称', '参数结构', '返回内容'])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setHighlightSections(False)
        self.table.setColumnWidth(1, 96)
        self.table.setColumnWidth(2, 286)
        tools_lay.addWidget(self.table, 1)

        self.empty_tools_hint = label('尚未接入本机服务。连接 stdio 服务后将在此显示全部工具，默认均为未授权关闭。', 'emptyHint', wrap=True)
        self.empty_tools_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_panel = QWidget(objectName='insetRow')
        empty = QVBoxLayout(self.empty_panel)
        empty.addStretch()
        empty.addWidget(self.empty_tools_hint)
        self.example_button = button('载入离线示例', self.example)
        empty.addWidget(self.example_button, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        tools_lay.addWidget(self.empty_panel, 1)

        tools_lay.addWidget(hairline(0))

        self.budget = QSpinBox(minimum=512, maximum=32768, value=4096, singleStep=512)
        self.budget.setSuffix(' B')
        self.budget.setFixedWidth(108)
        self.save = button('应用权限', self.apply, True)
        self.save.setEnabled(False)

        action_bar = QWidget(objectName='actionBar')
        action_bar.setFixedHeight(54)
        action_bar.setStyleSheet('#actionBar {background: #fafafa; border-bottom-left-radius: 9px; border-bottom-right-radius: 9px;}')
        abar = QHBoxLayout(action_bar)
        abar.setContentsMargins(14, 10, 14, 10)
        abar.setSpacing(10)
        abar.addWidget(icon_badge('budget', 24))
        abar.addWidget(label('单次正文上限', 'rowTitle'))
        abar.addWidget(self.budget)
        abar.addStretch()
        abar.addWidget(label('避免授权终端、文件读取与网络诊断', 'rowSub'))
        abar.addWidget(self.save)
        tools_lay.addWidget(action_bar)
        layout.addWidget(tools_card, 1)

        self.counts = label('', 'counts')
        foot = QHBoxLayout()
        foot.setContentsMargins(6, 0, 6, 0)
        foot.addWidget(self.counts)
        foot.addStretch()
        layout.addLayout(foot)

        self.populate_tools()

    def _browse_program(self):
        filename, _ = QFileDialog.getOpenFileName(self.program, '选择 MCP 服务或解释器')
        if filename:
            self.program.setText(filename)

    def _on_conn_switch(self):
        self.conn_switch.setChecked(not self.app.state()['sample'])
        self.connect_service()

    def populate_tools(self):
        tools = getattr(self.app, 'tools', {}) or {}
        rules = self.app.state().get('rules', {})
        self.table.setRowCount(len(tools))
        tool_icon = svg_icon('tool_dot', 18)
        for i, (name, tool) in enumerate(tools.items()):
            item = QTableWidgetItem(name)
            item.setIcon(tool_icon)
            self.table.setItem(i, 0, item)

            btn_wrap = QWidget(objectName='insetRow')
            btn_lay = QHBoxLayout(btn_wrap)
            btn_lay.setContentsMargins(8, 6, 8, 6)
            btn_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            inspect_btn = button('查看', lambda t=tool: self.show_tool(t), role='tableBtn')
            inspect_btn.setFixedHeight(28)
            btn_lay.addWidget(inspect_btn)
            self.table.setCellWidget(i, 1, btn_wrap)

            choice = SegmentedControl(
                ['关闭', '仅摘要', '过滤后正文'],
                accents=['', 'blue', 'amber'],
                margins=(6, 8, 12, 8),
            )
            mode = rules.get(name)
            choice.setCurrentIndex(1 if mode == 'summary' else 2 if mode == 'filtered' else 0)
            self.table.setCellWidget(i, 2, choice)
            self.table.setRowHeight(i, 48)

        has_tools = len(tools) > 0
        self.table.setVisible(has_tools)
        self.empty_panel.setVisible(not has_tools)
        self.example_button.setVisible(self.app.state()['sample'])
        connected = not self.app.state()['sample']
        self.conn_switch.setChecked(connected)
        self.connection.setText('断开服务' if connected else '连接服务')
        self.save.setEnabled(has_tools)
        if not connected and has_tools:
            self.connection.setText('退出示例')
        if connected and not has_tools:
            self.empty_tools_hint.setText('没有可授权的工具，请检查 MCP 服务。')
        else:
            self.empty_tools_hint.setText('连接本机服务后可在此审核工具，默认关闭所有权限。')

    def example(self):
        tools = [dict(name='sample_status', inputSchema={'type':'object', 'properties':{}},
                      annotations={'readOnlyHint':True})]
        server = SimpleNamespace(sample=True, tools=tools)
        self.connected((gateway.Gateway(server, self.root), ''))
        self.note('离线示例仅用于体验授权流程。可在「脱敏预览」比较返回内容。')

    def update_counts(self):
        s = self.app.state()
        self.counts.setText(
            f"开放 {len(s['rules'])} / {len(s['tools'])}  ·  拦截 {s['blocked']}  ·  "
            f"调用 {s['calls']} 次  ·  返回 {s['before']} → {s['after']} B"
        )

    def connect_service(self):
        if not self.app.state()['sample'] or self.app.tools:
            self.stop_service()
            self.app = gateway.Gateway(SimpleNamespace(tools=[], sample=True), self.root)
            self.populate_tools()
            self.update_counts()
            self.note('服务已断开，远程监听和本次授权已关闭。')
            return
        program = self.program.text().strip()
        if not program:
            self.note('请先选择可执行程序。', True)
            return
        command = [program, *self.args.toPlainText().splitlines()]

        def connect():
            server = gateway.LocalServer(command)
            try:
                app = gateway.Gateway(server, self.root)
            except Exception:
                server.close()
                raise
            path = self.root/'connection.json'
            if path.exists():
                try:
                    app.serve_peer(json.loads(path.read_bytes()))
                except Exception:
                    return app, '本机服务已连接，未能恢复私网监听。请检查 Tailscale、端口占用并重连。'
            return app, ''
        self.start(connect, self.connected, '正在读取工具列表…', '连接失败。请检查程序、参数和 stdio 协议。')

    def connected(self, result):
        self.app, warning = result
        self.populate_tools()
        self.update_counts()
        self.note(warning or ('已恢复私网监听，请重新审核工具。' if self.app.listener else '本机服务已连接。请选择权限后应用。'), bool(warning))

    def show_tool(self, tool):
        box = QMessageBox(self)
        box.setWindowTitle('工具参数结构')
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(json.dumps(tool, indent=2, ensure_ascii=False))
        box.exec()

    def apply(self):
        rules = {}
        for i, name in enumerate(self.app.tools):
            index = self.table.cellWidget(i, 2).currentIndex()
            if index:
                rules[name] = ('summary', 'filtered')[index - 1]
        try:
            self.app.preferences({'rules': rules, 'budget': self.budget.value()})
        except ValueError:
            self.note('工具声明过大，请减少授权工具。', True)
            return
        self.update_counts()
        self.note(f"已应用，工具列表 {self.app.state()['sent']} 字节。请在客户端刷新工具。")

    def preview_page(self, layout):
        layout.addLayout(section_bar('过滤策略', label('预览只在本机运行，不发送至外部网络', 'rowSub')))

        ctrl_card, ctrl_lay = make_card()
        self.mode = SegmentedControl(['仅摘要', '过滤后正文'], accents=['blue', 'amber'])
        self.reset_sample_btn = button('恢复示例', self.reset_sample)
        self.preview_btn = button('预览结果', self.preview, True)

        ctrl_row = QWidget(objectName='insetRow')
        crow = QHBoxLayout(ctrl_row)
        crow.setContentsMargins(14, 10, 14, 10)
        crow.setSpacing(10)
        crow.addWidget(icon_badge('preview', 24))
        crow.addWidget(label('返回内容模式', 'rowTitle'))
        crow.addStretch()
        crow.addWidget(self.mode)
        crow.addWidget(self.reset_sample_btn)
        crow.addWidget(self.preview_btn)
        ctrl_lay.addWidget(ctrl_row)
        layout.addWidget(ctrl_card)

        self.byte_count = label('', 'accent')
        layout.addLayout(section_bar('发送前后对比', self.byte_count))

        diff_card, diff_lay = make_card()
        split = QHBoxLayout()
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(0)

        mono = QFont('Consolas' if sys.platform == 'win32' else 'Menlo', 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(0)
        left_col.addWidget(label('原始输入（JSON 或普通文本）', 'paneHead'))
        self.sample = QPlainTextEdit(DEFAULT_SAMPLE_JSON)
        self.sample.setObjectName('codePane')
        self.sample.setFont(mono)
        left_col.addWidget(self.sample, 1)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)
        right_col.addWidget(label('脱敏后输出', 'paneHead'))
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setObjectName('codePaneReadOnly')
        self.output.setFont(mono)
        right_col.addWidget(self.output, 1)

        split.addLayout(left_col, 1)
        split.addWidget(QFrame(objectName='vHairline'))
        split.addLayout(right_col, 1)
        diff_lay.addLayout(split, 1)
        layout.addWidget(diff_card, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(6, 0, 6, 0)
        foot.addWidget(label('数值按 UTF-8 字节统计，实际 token 用量由模型决定。正文过滤不能识别所有敏感信息。', 'counts'))
        foot.addStretch()
        layout.addLayout(foot)

        self.mode.currentIndexChanged.connect(self.preview)
        self.preview()

    def reset_sample(self):
        self.sample.setPlainText(DEFAULT_SAMPLE_JSON)
        self.mode.setCurrentIndex(0)
        self.preview()
        self.note('已恢复默认示例内容。')

    def preview(self):
        text = self.sample.toPlainText()
        try:
            out = policy.result({'content': [{'type': 'text', 'text': text}]},
                                self.mode.currentIndex() == 1, self.budget.value())['content'][0]['text']
        except (ValueError, RecursionError):
            self.note('输入过于复杂或格式不支持。', True)
            return
        self.output.setPlainText(out)
        self.byte_count.setText(f'{len(text.encode())} → {len(out.encode())} 字节')

    def deploy_page(self, layout):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(objectName='scrollBody')
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 4, 0)
        inner.setSpacing(12)

        inner.addLayout(section_bar('目标节点与账号', label('创建独立普通账号并验证 Tailscale 回连', 'rowSub')))

        node_card, node_lay = make_card()
        self.peers = QComboBox()
        self.peers.setMinimumWidth(198)
        self.port = QSpinBox(minimum=1, maximum=65535, value=22)
        self.port.setFixedWidth(116)
        self.admin = QLineEdit('root')
        self.admin.setFixedWidth(240)
        self.worker = QLineEdit('mcpclient')
        self.worker.setFixedWidth(240)

        node_lay.addWidget(self._setting_row(
            'network', 'Tailscale 节点',
            row(None, self.peers, button('刷新节点', self.refresh)),
            subtitle='仅展示 Tailscale 私网对端',
        ))
        node_lay.addWidget(hairline(50))
        node_lay.addWidget(self._setting_row('stdio', 'SSH 端口', row(None, self.port), subtitle='Linux VPS 远程端口'))
        node_lay.addWidget(hairline(50))
        node_lay.addWidget(self._setting_row('user', '部署管理员', row(None, self.admin), subtitle='用于初始化账号与 ACL 权限'))
        node_lay.addWidget(hairline(50))
        node_lay.addWidget(self._setting_row('orca', '新运行账号', row(None, self.worker), subtitle='隔离运行 Claude Code 的普通账号'))
        inner.addWidget(node_card)

        inner.addLayout(section_bar('SSH 认证凭据', label('口令与密码仅用于本次部署', 'rowSub')))

        auth_card, auth_lay = make_card()
        self.key = QLineEdit(placeholderText='可留空，使用 SSH Agent 或密码')
        self.key.setMinimumWidth(190)
        self.phrase = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText='私钥无口令可留空')
        self.phrase.setFixedWidth(240)
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText='使用私钥或 Agent 时可留空')
        self.password.setFixedWidth(240)

        auth_lay.addWidget(self._setting_row(
            'ssh', '私钥文件',
            row(None, self.key, button('浏览…', self._browse_key)),
            subtitle='支持 OpenSSH 私钥',
        ))
        auth_lay.addWidget(hairline(50))
        auth_lay.addWidget(self._setting_row('preview', '私钥口令', row(None, self.phrase), subtitle='解密加密私钥时填写'))
        auth_lay.addWidget(hairline(50))
        auth_lay.addWidget(self._setting_row('preview', 'SSH 密码', row(None, self.password), subtitle='管理员登录密码'))
        inner.addWidget(auth_card)

        deploy_btn = button('核对指纹并一键部署', self.probe, True)
        inner.addLayout(section_bar('部署输出与验证命令', deploy_btn))

        cmd_card, cmd_lay = make_card()
        self.command = QPlainTextEdit(readOnly=True, placeholderText='成功后，在 VPS 管理终端运行这里生成的命令。')
        self.command.setObjectName('codePaneReadOnly')
        self.command.setFixedHeight(68)
        cmd_lay.addWidget(self.command)
        inner.addWidget(cmd_card)
        inner.addStretch()

        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

    def _browse_key(self):
        filename, _ = QFileDialog.getOpenFileName(self.key, '选择 SSH 私钥')
        if filename:
            self.key.setText(filename)

    def refresh(self):
        self.peers.clear()

        def display(data):
            self.peers.addItems(data['peers'])
            self.note('仅展示 Tailscale 私网地址。' if data['peers'] else '未找到对端，请检查两端 Tailscale 登录和访问策略。', not data['peers'])
        self.start(lambda: self.app.state(True), display, '正在核对 Tailscale 节点…', '无法检查网络。')

    def probe(self):
        if self.app.state()['sample'] or not self.peers.currentText():
            self.note('请先连接本机服务并选择 Tailscale 节点。', True)
            return
        self.command.clear()
        body = dict(peer=self.peers.currentText(), port=self.port.value(),
                    admin=self.admin.text().strip(), worker=self.worker.text().strip())

        def confirm(data):
            fp = data['fingerprint']
            if QMessageBox.question(
                self, '核对 SSH 主机指纹',
                f"{body['peer']}    {fp}\n\n请从可信渠道核对指纹。将创建或检查 {body['worker']}，"
                "更新 Tailscale 管理目录 ACL、systemd 配置和连接凭据，必要时安装 acl 和 Claude Code。确认部署？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                self.note('已取消部署。')
                return
            body.update(confirmed=True, fingerprint=fp, key=self.key.text(), passphrase=self.phrase.text(),
                        password=self.password.text())
            self.password.clear()
            self.phrase.clear()
            self.start(lambda: self.app.deploy(body, False), self.deployed, '部署和验证中，可能需要几分钟…',
                       '部署未完成，请检查 SSH 认证、sudo 权限、端口和 Tailscale 状态。')
        self.start(lambda: self.app.deploy(body, True), confirm, '正在获取 SSH 主机指纹…',
                   '无法核对指纹，请检查账号名、SSH 端口和 Tailscale 网络。')

    def deployed(self, result):
        self.command.setPlainText(result.get('command', ''))
        self.note(result.get('error') or '部署成功，普通账号已通过回连检查。', 'error' in result)

    def orca_page(self, layout):
        layout.addLayout(section_bar('可选本机集成', label('Orca 桌面端扩展插件', 'rowSub')))

        hero_card, hero_lay = make_card()
        hero_row = QWidget(objectName='insetRow')
        hbox = QHBoxLayout(hero_row)
        hbox.setContentsMargins(16, 14, 16, 14)
        hbox.setSpacing(14)
        hbox.addWidget(icon_badge('orca', 46), 0, Qt.AlignmentFlag.AlignVCenter)

        meta = QVBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        meta.setSpacing(3)
        self.version = label('等待检测', 'accent')
        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(10)
        title_line.addWidget(label('Orca Toolkit', 'title'))
        title_line.addWidget(self.version)
        title_line.addStretch()
        meta.addLayout(title_line)
        meta.addWidget(label('在 Orca 内管理账号、下载任务、GPU 工作流和部署，部分旧模块仅支持 Windows。', 'rowSub', wrap=True))
        hbox.addLayout(meta, 1)

        self.install = button('安装插件', self.install_plugin, True)
        self.install.setEnabled(False)
        hbox.addWidget(self.install, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_lay.addWidget(hero_row)
        layout.addWidget(hero_card)

        layout.addLayout(section_bar('来源与权限声明'))

        info_card, info_lay = make_card()
        info_lay.addWidget(self._setting_row('orca', '安装来源', row(None, label('随应用内置的 local-tools.toolkit', 'rowValue'))))
        info_lay.addWidget(hairline(50))
        info_lay.addWidget(self._setting_row('preview', '运行权限', row(None, label('受信任的本机进程，可访问本机文件和网络', 'rowValue'))))
        info_lay.addWidget(hairline(50))
        info_lay.addWidget(self._setting_row('args', '声明能力', row(None, label('显示系统通知（notifications:show）', 'rowValue'))))
        info_lay.addWidget(hairline(50))

        self.digest = label('', 'rowSub')
        self.digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_lay.addWidget(self._setting_row('ssh', '内容指纹', row(None, self.digest)))
        layout.addWidget(info_card)

        layout.addLayout(section_bar('本机 Orca CLI'))

        cli_card, cli_lay = make_card()
        cli_lay.addWidget(self._setting_row(
            'stdio', 'Orca 可执行文件',
            row(None, button('选择 Orca CLI…', self.pick), button('重新检测', self.detect)),
            subtitle='需先启动 Orca 并开启插件系统',
        ))
        layout.addWidget(cli_card)

        layout.addStretch()
        foot = QHBoxLayout()
        foot.setContentsMargins(6, 0, 6, 0)
        foot.addWidget(label('不会自动降级、覆盖开发版或强制启用已禁用的插件。', 'counts'))
        foot.addStretch()
        layout.addLayout(foot)

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择可信的 Orca CLI 可执行文件')
        if path:
            self.toolkit.exe = path
            self.detect()

    def detect(self):
        self.review = None
        self.install.setEnabled(False)
        self.version.setText('等待检测')
        self.digest.clear()
        self.start(self.toolkit.detect, self.detected, '正在检查本机 Orca 和插件权限…', '检测失败，请检查 Orca CLI 版本。')

    def detected(self, info):
        self.review = info
        self.version.setText(f"内置 v{info['version']}  /  本机 " + ('v' + info['current'] if info['current'] else '未安装'))
        self.digest.setText(info['digest'])
        self.install.setText('升级插件' if info['current'] else '安装插件')
        self.install.setEnabled(info['upgrade'])
        notes = {'pending': '请在 Orca 中核对并重新授权插件。', 'disabled': '插件已禁用，请在 Orca 中手动启用。',
                 'missing': '已找到 Orca，可以安装内置插件。'}
        self.note(notes.get(info['status'], '有新版本可用。' if info['upgrade'] else '本机版本已核对。插件状态 ' + str(info['status'])))

    def install_plugin(self):
        info = self.review
        if not info or not info['upgrade']:
            return
        answer = QMessageBox.question(
            self, '确认信任并安装',
            f"Orca Toolkit v{info['version']}\n{info['digest']}\n\n允许插件以当前用户权限运行本机代码、"
            "访问文件和网络并显示系统通知？升级会替换已安装的插件文件。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.install.setEnabled(False)
            self.start(lambda: self.toolkit.install(info), self.detected, '正在安装并核对版本…', '安装未完成，请重新检测。')

    def stop_service(self):
        if self.app.listener:
            self.app.listener.shutdown()
            self.app.listener.server_close()
        if not self.app.state()['sample']:
            self.app.backend.close()

    def closeEvent(self, event):
        if self.job:
            self.note('请等待当前操作完成再关闭。')
            event.ignore()
            return
        self.stop_service()
        event.accept()


def main():
    smoke = '--smoke-test' in sys.argv
    updater = updates.Updater(Path.home()/'.private-mcp')

    def launch(command):
        try:
            subprocess.Popen(command, env=updates.environment())
            return True
        except OSError:
            return False

    if not smoke:
        pending = updater.pending()
        if pending and launch(pending):
            return 0
    if smoke:
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    qt = QApplication([sys.argv[0]])
    if smoke and os.name == 'nt':
        QFontDatabase.addApplicationFont(str(Path(os.environ['WINDIR'])/'Fonts/msyh.ttc'))
    if sys.platform == 'win32':
        font = qt.font()
        font.setFamily('Microsoft YaHei UI')
        qt.setFont(font)
    qt.setStyle('Fusion')
    qt.setStyleSheet(STYLE)
    with tempfile.TemporaryDirectory(prefix='harbor-') as temp:
        root = Path(temp) if smoke else Path.home()/'.private-mcp'
        source = bundle.extract(temp)
        window = Window(source, root, smoke)

        def version_status():
            window.release.setText('v' + updates.VERSION + ' · ' + updater.status)
            if updater.ready and not window.job and window.app.state()['sample'] and not qt.activeModalWidget():
                if launch(updater.ready):
                    window.close()
                else:
                    updater.ready = None
                    updater.status = '启动失败，保留当前版本'

        version_status()
        if not smoke:
            updater.start()
            window.stats.timeout.connect(version_status)
            qt.aboutToQuit.connect(updater.stop.set)
        window.show()
        if smoke:
            assert os.environ.get('HARBOR_EXPECTED_VERSION', updates.VERSION) == updates.VERSION
            assert updates.client_update(gateway.HERE, 0)
            from transport import paramiko_module
            paramiko_module()
            for file in (gateway.HERE/'provision.py', gateway.HERE/'relay.py', gateway.GPU/'plugin/tailnet.py'):
                compile(file.read_bytes(), file.name, 'exec')
            assert json.loads((source/'orca-plugin.json').read_bytes())['id'] == 'toolkit'
            assert (source/'main.mjs').is_file()
            assert json.loads(window.output.toPlainText()) == {'status': 'ready', 'count': 3}
            for index in range(4):
                window.select(index)
                qt.processEvents()
                if '--screenshots' in sys.argv:
                    window.grab().save(f'harbor-{index}.png')
            window.select(0)
            window.example()
            window.table.cellWidget(0, 2).setCurrentIndex(1)
            window.apply()
            assert window.app.rules == {'sample_status':'summary'}
            window.connect_service()
            assert not window.app.rules
            window.close()
            return 0
        return qt.exec()


if __name__ == '__main__':
    sys.exit(main())
