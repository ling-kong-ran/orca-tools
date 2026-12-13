"""Native MCP Harbor console. No HTTP management endpoint or browser in this process."""
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QRectF, QPointF
from PySide6.QtGui import QFontDatabase, QIcon, QPixmap, QPainter, QPen, QColor, QPainterPath
from PySide6.QtWidgets import (
    QApplication, QWidget, QFrame, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QComboBox, QSpinBox, QVBoxLayout, QHBoxLayout, QGridLayout, QStackedWidget,
    QFileDialog, QMessageBox, QTableWidget, QHeaderView, QTableWidgetItem, QAbstractItemView,
)
import bundle
from orca import Toolkit, OrcaError

sys.path.insert(0, str(bundle.ROOT/'services/mcp-gateway'))
import gateway
import policy
import updates

from theme import glyph

NAV_ICONS = ['server', 'shield', 'rocket', 'plugin']

STYLE = """
QWidget {
    background-color: #FAFBFD;
    color: #16202A;
    font-size: 13px;
}
QFrame#topbar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #E9EEF5;
}
QFrame#surface, QFrame#emptySheet {
    background-color: #FFFFFF;
    border: 1px solid #E9EEF5;
    border-radius: 14px;
}
QFrame#telemetryStrip {
    background-color: #F6F9FC;
    border: 1px solid #E9EEF5;
    border-radius: 12px;
}
QFrame#divider {
    background-color: #E9EEF5;
    max-height: 1px;
    min-height: 1px;
    border: none;
}
QFrame#vdivider {
    background-color: #E2E8F0;
    max-width: 1px;
    min-width: 1px;
    border: none;
}
QFrame#metaBox {
    background-color: #F8FAFC;
    border: 1px solid #E9EEF5;
    border-radius: 10px;
}
QFrame#badge {
    background-color: #EEF4FF;
    border: 1px solid #D6E4FF;
    border-radius: 12px;
}
QFrame#statusbar {
    background-color: #FFFFFF;
    border-top: 1px solid #E9EEF5;
}
QLabel {
    background: transparent;
    color: #16202A;
}
QLabel#brand {
    font-size: 15px;
    font-weight: 700;
    color: #16202A;
}
QLabel#title {
    font-size: 17px;
    font-weight: 700;
    color: #16202A;
}
QLabel#section {
    font-size: 14px;
    font-weight: 600;
    color: #16202A;
}
QLabel#normal {
    font-size: 13px;
    font-weight: 600;
    color: #16202A;
}
QLabel#muted {
    font-size: 12px;
    color: #64748B;
}
QLabel#foot {
    font-size: 12px;
    color: #64748B;
}
QLabel#metric {
    font-size: 13px;
    font-weight: 600;
    color: #16202A;
}
QLabel#accent {
    font-size: 12px;
    font-weight: 600;
    color: #1D63ED;
}
QLabel#pill {
    font-size: 12px;
    font-weight: 600;
    color: #1D63ED;
    background-color: #EEF4FF;
    border: 1px solid #D6E4FF;
    border-radius: 10px;
    padding: 3px 10px;
}
QLabel#mono {
    font-family: Consolas, 'Cascadia Mono', monospace;
    font-size: 12px;
    color: #475569;
    background-color: #F8FAFC;
    border: 1px solid #E9EEF5;
    border-radius: 8px;
    padding: 6px 10px;
}
QLabel#status {
    font-size: 12px;
    color: #475569;
    padding: 2px 4px;
}
QLabel#status[error="true"] {
    color: #B91C1C;
    font-weight: 600;
}
QFrame#statusbar[error="true"] {
    background-color: #FEF2F2;
    border-top: 1px solid #FECACA;
}
QPushButton {
    background-color: #FFFFFF;
    color: #16202A;
    border: 1px solid #D8E1EE;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 500;
    min-height: 20px;
}
QPushButton:hover {
    background-color: #F4F7FB;
    border-color: #C2D0E3;
}
QPushButton:pressed {
    background-color: #E9EEF5;
}
QPushButton:disabled {
    background-color: #F8FAFC;
    color: #94A3B8;
    border-color: #E9EEF5;
}
QPushButton#primary {
    background-color: #1D63ED;
    color: #FFFFFF;
    border: 1px solid #1D63ED;
    font-weight: 600;
}
QPushButton#primary:hover {
    background-color: #1554D1;
    border-color: #1554D1;
}
QPushButton#primary:pressed {
    background-color: #1045B0;
    border-color: #1045B0;
}
QPushButton#primary:disabled {
    background-color: #B6CCF8;
    border-color: #B6CCF8;
    color: #FFFFFF;
}
QPushButton#navBtn {
    background-color: transparent;
    color: #64748B;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 500;
    min-height: 22px;
}
QPushButton#navBtn:hover {
    background-color: #F3F6FA;
    color: #16202A;
}
QPushButton#navBtn:checked {
    background-color: #EEF4FF;
    color: #1D63ED;
    border-color: #D6E4FF;
    font-weight: 600;
}
QPushButton#ghostBtn {
    background-color: #F8FAFC;
    color: #475569;
    border: 1px solid #E2E8F0;
    border-radius: 7px;
    padding: 4px 12px;
    font-size: 12px;
    min-height: 18px;
}
QPushButton#ghostBtn:hover {
    background-color: #EEF4FF;
    color: #1D63ED;
    border-color: #C7DBFF;
}
QFrame#tierPill {
    background-color: #F3F6FA;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
}
QPushButton#tierBtn {
    background-color: transparent;
    color: #64748B;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 500;
    min-height: 18px;
}
QPushButton#tierBtn:hover {
    color: #16202A;
    background-color: #E9EEF5;
}
QPushButton#tierBtn:checked[tone="off"] {
    background-color: #FFFFFF;
    color: #334155;
    border-color: #CBD5E1;
    font-weight: 600;
}
QPushButton#tierBtn:checked[tone="safe"] {
    background-color: #1D63ED;
    color: #FFFFFF;
    border-color: #1D63ED;
    font-weight: 600;
}
QPushButton#tierBtn:checked[tone="warn"] {
    background-color: #FFFBEB;
    color: #B45309;
    border-color: #F59E0B;
    font-weight: 600;
}
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background-color: #FFFFFF;
    color: #16202A;
    border: 1px solid #D8E1EE;
    border-radius: 8px;
    padding: 6px 10px;
    selection-background-color: #DBEAFE;
    selection-color: #16202A;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #1D63ED;
}
QPlainTextEdit#codeInput {
    font-family: Consolas, 'Cascadia Mono', monospace;
    font-size: 12px;
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 12px;
}
QPlainTextEdit#codeOutput {
    font-family: Consolas, 'Cascadia Mono', monospace;
    font-size: 12px;
    color: #0F294A;
    background-color: #F4F8FF;
    border: 1px solid #D6E4FF;
    border-radius: 10px;
    padding: 12px;
}
QPlainTextEdit#commandOut {
    font-family: Consolas, 'Cascadia Mono', monospace;
    font-size: 12px;
    color: #1E293B;
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 9px;
    padding: 10px;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #16202A;
    border: 1px solid #D8E1EE;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #EEF4FF;
    selection-color: #1D63ED;
    outline: none;
}
QTableWidget {
    background-color: #FFFFFF;
    color: #16202A;
    border: 1px solid #E9EEF5;
    border-radius: 14px;
    gridline-color: #F1F5F9;
    outline: none;
}
QTableWidget::item {
    padding: 6px 14px;
    border-bottom: 1px solid #F1F5F9;
    color: #16202A;
}
QHeaderView::section {
    background-color: #F8FAFC;
    color: #64748B;
    font-size: 12px;
    font-weight: 600;
    border: none;
    border-bottom: 1px solid #E9EEF5;
    padding: 10px 14px;
    text-align: left;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 2px 4px 2px;
}
QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #94A3B8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QMessageBox {
    background-color: #FFFFFF;
}
QMessageBox QLabel {
    color: #16202A;
    font-size: 13px;
}
"""


def card():
    frame = QFrame(objectName='surface')
    box = QVBoxLayout(frame)
    box.setContentsMargins(20, 16, 20, 16)
    box.setSpacing(10)
    return frame, box


def symbol(name, size=18, color='#1D63ED'):
    image = QLabel()
    image.setPixmap(glyph(name, color).pixmap(size, size))
    return image


def icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#1D63ED'))
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)
    p.setPen(QPen(QColor('#FFFFFF'), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(26, 12, 12, 12)
    p.drawLine(32, 24, 32, 48)
    p.drawLine(22, 30, 42, 30)
    p.drawArc(14, 18, 36, 32, 205 * 16, 130 * 16)
    p.end()
    return QIcon(pix)


class HarborIllustration(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(240, 108)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Soft porcelain mist halo
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#F1F6FF'))
        p.drawEllipse(QRectF(64, 12, 112, 72))

        # Subtle beacon signal arcs
        for radius, alpha in [(22, 95), (34, 55)]:
            pen = QPen(QColor(29, 99, 237, alpha), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(120 - radius, 30 - radius, radius * 2, radius * 2), 20 * 16, 45 * 16)
            p.drawArc(QRectF(120 - radius, 30 - radius, radius * 2, radius * 2), 115 * 16, 45 * 16)

        # Minimalist harbor lighthouse & pier
        slate = QPen(QColor('#334155'), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(slate)
        p.setBrush(QColor('#FFFFFF'))
        tower = QPainterPath()
        tower.moveTo(111, 74)
        tower.lineTo(115, 36)
        tower.lineTo(125, 36)
        tower.lineTo(129, 74)
        tower.closeSubpath()
        p.drawPath(tower)

        # Lantern room & dome
        p.setBrush(QColor('#1D63ED'))
        p.setPen(QPen(QColor('#1D63ED'), 1.5))
        p.drawRoundedRect(QRectF(115.5, 26, 9, 9), 2, 2)
        p.setPen(slate)
        p.drawLine(QPointF(112, 36), QPointF(128, 36))
        p.drawArc(QRectF(115, 21, 10, 9), 0, 180 * 16)

        # Quiet moored boat silhouette on the left
        boat_pen = QPen(QColor('#64748B'), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(boat_pen)
        p.setBrush(QColor('#FFFFFF'))
        hull = QPainterPath()
        hull.moveTo(48, 70)
        hull.lineTo(80, 70)
        hull.lineTo(75, 77)
        hull.lineTo(53, 77)
        hull.closeSubpath()
        p.drawPath(hull)
        p.drawLine(QPointF(64, 70), QPointF(64, 51))
        sail = QPainterPath()
        sail.moveTo(64, 52)
        sail.lineTo(76, 66)
        sail.lineTo(64, 66)
        sail.closeSubpath()
        p.setBrush(QColor('#EEF4FF'))
        p.setPen(QPen(QColor('#1D63ED'), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(sail)

        # Pier baseline & calm harbor waves
        p.setPen(QPen(QColor('#CBD5E1'), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(94, 74), QPointF(192, 74))

        wave1 = QPainterPath()
        wave1.moveTo(28, 84)
        wave1.cubicTo(58, 78, 88, 90, 120, 84)
        wave1.cubicTo(152, 78, 182, 90, 212, 84)
        p.setPen(QPen(QColor('#93C5FD'), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(wave1)

        wave2 = QPainterPath()
        wave2.moveTo(58, 94)
        wave2.cubicTo(86, 89, 114, 98, 142, 93)
        wave2.cubicTo(162, 90, 174, 94, 186, 93)
        p.setPen(QPen(QColor('#CBD5E1'), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(wave2)
        p.end()


class StatusDot(QWidget):
    def __init__(self, color='#CBD5E1', parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(10, 10)

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(1, 1, 8, 8)
        p.end()


class TierControl(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._index = 0
        outer = QHBoxLayout(self)
        outer.setContentsMargins(6, 7, 10, 7)
        outer.setSpacing(0)
        pill = QFrame(objectName='tierPill')
        box = QHBoxLayout(pill)
        box.setContentsMargins(3, 3, 3, 3)
        box.setSpacing(2)
        self._buttons = []
        for i, (text, tone) in enumerate([('关闭', 'off'), ('仅摘要', 'safe'), ('过滤后正文', 'warn')]):
            btn = QPushButton(text)
            btn.setObjectName('tierBtn')
            btn.setProperty('tone', tone)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, idx=i: self.setCurrentIndex(idx))
            box.addWidget(btn)
            self._buttons.append(btn)
        outer.addWidget(pill)
        self.setCurrentIndex(0)

    def currentIndex(self):
        return self._index

    def setCurrentIndex(self, index):
        self._index = int(index)
        for i, btn in enumerate(self._buttons):
            btn.setChecked(i == self._index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)


def label(text, role='muted'):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    item.setObjectName(role)
    return item


def button(title, action, primary=False, role=None):
    item = QPushButton(title)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.clicked.connect(lambda: action())
    if primary:
        item.setObjectName('primary')
    elif role:
        item.setObjectName(role)
    return item


def row(*widgets, spacing=8):
    box = QHBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(spacing)
    for widget in widgets:
        if widget is None:
            box.addStretch()
        else:
            if isinstance(widget, QLabel):
                widget.setWordWrap(False)
            box.addWidget(widget)
    return box


def file_input(field, title):
    def browse():
        filename, _ = QFileDialog.getOpenFileName(field, title)
        if filename:
            field.setText(filename)
    return row(field, button('浏览…', browse))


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
        self.setMinimumSize(880, 650)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top horizontal header bar
        topbar = QFrame(objectName='topbar')
        topbar.setFixedHeight(60)
        self._top_layout = QHBoxLayout(topbar)
        self._top_layout.setContentsMargins(28, 0, 28, 0)
        self._top_layout.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(30, 30))
        self._top_layout.addWidget(logo)
        self._top_layout.addWidget(label('MCP Harbor', 'brand'))
        self._top_layout.addSpacing(18)

        self.nav = []
        self.stack = QStackedWidget()
        pages = [
            ('服务与工具', self.tools_page),
            ('脱敏预览', self.preview_page),
            ('一键部署', self.deploy_page),
            ('Orca 插件', self.orca_page),
        ]
        for i, (title, build) in enumerate(pages):
            nav = button(' ' + title, lambda index=i: self.select(index), role='navBtn')
            nav.setCheckable(True)
            self.nav.append(nav)
            self._top_layout.addWidget(nav)

            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(14)
            build(layout)
            self.stack.addWidget(page)

        self._top_layout.addStretch()
        self.release = label('', 'foot')
        self.release.setWordWrap(False)
        badge = QFrame(objectName='badge')
        badge.setFixedHeight(30)
        badge_box = QHBoxLayout(badge)
        badge_box.setContentsMargins(9, 4, 10, 4)
        badge_box.setSpacing(5)
        badge_box.addWidget(symbol('shield', 13, '#1D63ED'))
        badge_box.addWidget(label('仅限 Tailscale', 'accent'))
        self._top_layout.addWidget(badge)
        outer.addWidget(topbar)

        # Centered single-column workspace
        self._body_layout = QVBoxLayout()
        self._body_layout.setContentsMargins(60, 20, 60, 16)
        self._body_layout.setSpacing(0)
        self._body_layout.addWidget(self.stack, 1)
        outer.addLayout(self._body_layout, 1)

        # Bottom status strip
        self._status_bar = QFrame(objectName='statusbar')
        self._status_layout = QHBoxLayout(self._status_bar)
        self._status_layout.setContentsMargins(60, 8, 60, 8)
        self.status = label('本机管理 · 默认关闭所有工具，远程连接仅限 Tailscale。', 'status')
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._status_layout.addWidget(self.status, 1)
        self._status_layout.addWidget(self.release)
        outer.addWidget(self._status_bar)

        self._sync_margins()
        self.select(0)
        self.stats = QTimer(self)
        self.stats.timeout.connect(self.update_counts)
        self.stats.start(2000)
        self.update_counts()

    def _sync_margins(self):
        margin = max(24, (self.width() - 960) // 2)
        self._top_layout.setContentsMargins(margin, 0, margin, 0)
        self._body_layout.setContentsMargins(margin, 18, margin, 14)
        self._status_layout.setContentsMargins(margin, 8, margin, 8)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_margins()

    def select(self, index):
        for n, item in enumerate(self.nav):
            item.setChecked(n == index)
            item.setIcon(glyph(NAV_ICONS[n], '#1D63ED' if n == index else '#64748B'))
        self.stack.setCurrentIndex(index)
        if not self.smoke:
            if index == 3:
                self.detect()
            if index == 2:
                self.refresh()

    def note(self, text, error=False):
        self.status.setProperty('error', error)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self._status_bar.setProperty('error', error)
        self._status_bar.style().unpolish(self._status_bar)
        self._status_bar.style().polish(self._status_bar)
        self.status.setText(text)

    def start(self, action, callback, progress, error):
        if self.job:
            return
        self.note(progress)
        self.stack.setEnabled(False)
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
        for nav in self.nav:
            nav.setEnabled(True)
        if error:
            self.note(error, True)
        else:
            self.callback(value)

    def tools_page(self, layout):
        # Compact inline connection & telemetry panel
        panel, box = card()
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(12)

        # Inline telemetry strip (replaces three heavy dashboard cards)
        strip = QFrame(objectName='telemetryStrip')
        strip_box = QHBoxLayout(strip)
        strip_box.setContentsMargins(14, 8, 14, 8)
        strip_box.setSpacing(14)
        self._dot = StatusDot('#CBD5E1')
        self.metrics = []
        items = [
            ('pulse', '状态', '#1D63ED'),
            ('tools', '已开放 / 发现', '#1D63ED'),
            ('bytes', '流量与调用', '#64748B'),
        ]
        for idx, (ico, title, color) in enumerate(items):
            if idx == 0:
                strip_box.addWidget(self._dot)
            else:
                strip_box.addWidget(QFrame(objectName='vdivider'))
                strip_box.addWidget(symbol(ico, 14, color))
            strip_box.addWidget(label(title, 'foot'))
            metric = label('', 'metric')
            strip_box.addWidget(metric)
            self.metrics.append(metric)
        strip_box.addStretch()
        hint = label('STDIO · 仅本机运行可信程序', 'foot')
        hint.setWordWrap(False)
        strip_box.addWidget(hint)
        box.addWidget(strip)

        # Compact single-row connection inputs
        self.program = QLineEdit(placeholderText='输入 MCP 程序路径，例如 python3 或 node')
        self.args = QPlainTextEdit(placeholderText='启动参数（每行一个，路径无需引号）')
        self.args.setFixedHeight(44)
        self.connection = button('连接服务', self.connect_service, True)
        self.connection.setMinimumWidth(96)

        inputs = QHBoxLayout()
        inputs.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(label('本机程序', 'foot'))
        left.addLayout(file_input(self.program, '选择 MCP 服务或解释器'))
        mid = QVBoxLayout()
        mid.setSpacing(4)
        mid.addWidget(label('启动参数', 'foot'))
        mid.addWidget(self.args)
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(label(' ', 'foot'))
        right.addWidget(self.connection)
        inputs.addLayout(left, 5)
        inputs.addLayout(mid, 4)
        inputs.addLayout(right, 0)
        box.addLayout(inputs)
        layout.addWidget(panel)

        # Hero: Tool permissions header
        self.blocked = label('', 'foot')
        layout.addLayout(row(label('工具权限', 'section'), label('逐项选择暴露级别，默认全部关闭', 'foot'), None, self.blocked))

        # Empty state with custom harbor line-art illustration
        self.empty = QFrame(objectName='emptySheet')
        empty = QVBoxLayout(self.empty)
        empty.setContentsMargins(24, 28, 24, 28)
        empty.setSpacing(10)
        empty.addStretch()
        empty.addLayout(row(None, HarborIllustration(), None))
        empty.addSpacing(4)
        empty.addLayout(row(None, label('尚未连接本机 MCP 服务', 'title'), None))
        empty.addLayout(row(None, label('连接服务后可在此逐项审核工具权限，所有工具默认关闭。', 'muted'), None))
        empty.addSpacing(6)
        empty.addLayout(row(None, button('载入离线示例', self.example), None))
        empty.addStretch()
        layout.addWidget(self.empty, 1)

        # Hero: Tool permissions table
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['工具名称', '参数结构', '权限级别'])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 96)
        self.table.setColumnWidth(2, 268)
        layout.addWidget(self.table, 1)
        self.table.hide()

        # Bottom budget & apply bar
        self.budget = QSpinBox(minimum=512, maximum=32768, value=4096, singleStep=512)
        self.budget.setFixedWidth(96)
        self.save = button('应用权限', self.apply, True)
        self.save.setMinimumWidth(104)
        self.save.setEnabled(False)
        layout.addLayout(row(
            label('单次正文上限（字节）', 'foot'),
            self.budget,
            label('过滤正文仍可能含隐私，避免授权终端与文件读取。', 'foot'),
            None,
            self.save,
            spacing=10,
        ))

    def update_counts(self):
        s = self.app.state()
        active = not self.table.isHidden()
        self.metrics[0].setText(('离线示例' if s['sample'] else '已连接') if active else '未连接')
        self._dot.set_color(('#D97706' if s['sample'] else '#1D63ED') if active else '#CBD5E1')
        self.metrics[1].setText(f"{len(s['rules'])} / {len(s['tools']) + s['blocked']}")
        self.metrics[2].setText(f"{s['before']} → {s['after']} B · {s['calls']} 次")
        self.blocked.setText(f"已拦截 {s['blocked']} 个不兼容工具" if active else '仅本次会话生效')

    def example(self):
        tools = [dict(name='sample_status', inputSchema={'type': 'object', 'properties': {}},
                      annotations={'readOnlyHint': True})]
        server = SimpleNamespace(sample=True, tools=tools)
        self.connected((gateway.Gateway(server, self.root), ''))
        self.note('离线示例仅供预览权限。请切换到「脱敏预览」比较不同的返回方式。')

    def connect_service(self):
        if not self.table.isHidden():
            self.stop_service()
            self.app = gateway.Gateway(SimpleNamespace(tools=[], sample=True), self.root)
            self.table.setRowCount(0)
            self.table.hide()
            self.empty.show()
            self.connection.setText('连接服务')
            self.save.setEnabled(False)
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
        self.empty.hide()
        self.table.show()
        self.table.setRowCount(len(self.app.tools))
        for i, (name, tool) in enumerate(self.app.tools.items()):
            item = QTableWidgetItem(name)
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            self.table.setItem(i, 0, item)

            wrap = QWidget()
            wrap.setStyleSheet('background: transparent;')
            wbox = QHBoxLayout(wrap)
            wbox.setContentsMargins(6, 0, 6, 0)
            wbox.addWidget(button('查看', lambda t=tool: self.show_tool(t), role='ghostBtn'))
            self.table.setCellWidget(i, 1, wrap)

            choice = TierControl()
            self.table.setCellWidget(i, 2, choice)
            self.table.setRowHeight(i, 52)
        self.connection.setText('退出示例' if self.app.state()['sample'] else '断开服务')
        self.save.setEnabled(True)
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
        self.mode = QComboBox()
        self.mode.addItems(['仅摘要', '过滤后正文'])
        self.mode.setMinimumWidth(140)
        self.size = label('', 'pill')
        layout.addLayout(row(
            label('脱敏预览', 'title'),
            label('本机对比发送前后的内容与字节变化', 'foot'),
            None,
            self.mode,
            self.size,
            button('预览结果', self.preview, True),
            spacing=10,
        ))

        panel, box = card()
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(12)
        panes = QHBoxLayout()
        panes.setSpacing(16)

        self.sample = QPlainTextEdit('{\n  "status": "ready", "count": 3,\n  "deviceName": "test-device",\n'
                                     '  "ip": "192.0.2.1", "dnsServers": ["resolver.example"]\n}')
        self.sample.setObjectName('codeInput')
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setObjectName('codeOutput')

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(label('原始返回（JSON 或文本）', 'normal'))
        left.addWidget(self.sample, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(label('脱敏后输出', 'normal'))
        right.addWidget(self.output, 1)

        panes.addLayout(left, 1)
        panes.addLayout(right, 1)
        box.addLayout(panes, 1)
        layout.addWidget(panel, 1)
        layout.addWidget(label('数值按 UTF-8 字节统计，实际 token 用量由模型决定。正文过滤不能识别所有敏感信息。', 'foot'))
        self.mode.currentIndexChanged.connect(self.preview)
        self.preview()

    def preview(self):
        text = self.sample.toPlainText()
        try:
            out = policy.result({'content': [{'type': 'text', 'text': text}]},
                                self.mode.currentIndex() == 1, self.budget.value())['content'][0]['text']
        except (ValueError, RecursionError):
            self.note('输入过于复杂或格式不支持。', True)
            return
        self.output.setPlainText(out)
        self.size.setText(f'{len(text.encode())} → {len(out.encode())} 字节')

    def deploy_page(self, layout):
        layout.addLayout(row(
            label('一键部署', 'title'),
            label('在 Linux VPS 创建独立账号、配置 Tailscale ACL 与 Claude Code 回连', 'foot'),
            None,
        ))

        self.peers = QComboBox()
        self.peers.setMinimumWidth(220)
        self.port = QSpinBox(minimum=1, maximum=65535, value=22)
        self.admin = QLineEdit('root')
        self.worker = QLineEdit('mcpclient')
        self.key = QLineEdit(placeholderText='可留空，使用 SSH Agent 或密码')
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText='可选')
        self.phrase = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText='如有私钥口令')

        panel, group = card()
        group.setContentsMargins(24, 22, 24, 22)
        group.setSpacing(16)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(12)

        choices = row(self.peers, button('刷新节点', self.refresh))
        choices.setStretch(0, 1)

        def field(caption, widget_or_layout):
            col = QVBoxLayout()
            col.setSpacing(5)
            col.addWidget(label(caption, 'foot'))
            if isinstance(widget_or_layout, QWidget):
                col.addWidget(widget_or_layout)
            else:
                col.addLayout(widget_or_layout)
            return col

        grid.addLayout(field('Tailscale 节点', choices), 0, 0)
        grid.addLayout(field('SSH 端口', self.port), 0, 1)
        grid.addLayout(field('部署管理员', self.admin), 1, 0)
        grid.addLayout(field('新运行账号', self.worker), 1, 1)
        grid.addLayout(field('私钥文件', file_input(self.key, '选择 SSH 私钥')), 2, 0, 1, 2)
        grid.addLayout(field('私钥口令', self.phrase), 3, 0)
        grid.addLayout(field('SSH 密码', self.password), 3, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        group.addLayout(grid)

        group.addWidget(QFrame(objectName='divider'))
        group.addLayout(row(
            label('将先核对远程 SSH 主机指纹，再执行配置与回连验证。', 'foot'),
            None,
            button('核对指纹并一键部署', self.probe, True),
        ))

        self.command = QPlainTextEdit(readOnly=True, placeholderText='部署成功后，在 VPS 管理终端运行这里生成的命令。')
        self.command.setObjectName('commandOut')
        self.command.setFixedHeight(84)
        group.addWidget(self.command)

        layout.addWidget(panel)
        layout.addStretch()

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
            if QMessageBox.question(self, '核对 SSH 主机指纹',
                    f"{body['peer']}    {fp}\n\n请从可信渠道核对指纹。将创建或检查 {body['worker']}，"
                    "更新 Tailscale 管理目录 ACL、systemd 配置和连接凭据，必要时安装 acl 和 Claude Code。确认部署？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
        layout.addLayout(row(
            label('Orca 插件', 'title'),
            label('可选集成 · 本机 Orca 桌面端', 'foot'),
            None,
        ))

        panel, group = card()
        group.setContentsMargins(26, 24, 26, 24)
        group.setSpacing(16)

        self.version = label('等待检测', 'pill')
        group.addLayout(row(symbol('plugin', 26, '#1D63ED'), label('Orca Toolkit', 'title'), None, self.version, spacing=10))
        group.addWidget(label('在 Orca 内管理账号、下载任务、GPU 工作流和部署。部分旧模块仅支持 Windows。', 'muted'))

        meta = QFrame(objectName='metaBox')
        meta_grid = QGridLayout(meta)
        meta_grid.setContentsMargins(16, 14, 16, 14)
        meta_grid.setHorizontalSpacing(18)
        meta_grid.setVerticalSpacing(10)
        specs = [
            ('安装来源', '随应用内置的 local-tools.toolkit'),
            ('运行权限', '受信任的本机进程，可访问本机文件和网络'),
            ('声明能力', '显示系统通知（notifications:show）'),
        ]
        for r, (k, v) in enumerate(specs):
            meta_grid.addWidget(label(k, 'foot'), r, 0)
            meta_grid.addWidget(label(v, 'normal'), r, 1)
        meta_grid.setColumnStretch(1, 1)
        group.addWidget(meta)

        self.digest = label('', 'mono')
        self.digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        group.addWidget(self.digest)

        self.install = button('安装插件', self.install_plugin, True)
        self.install.setEnabled(False)
        group.addLayout(row(button('选择 Orca CLI…', self.pick), button('重新检测', self.detect), None, self.install))
        group.addWidget(label('需先启动 Orca 并开启插件系统。不会自动降级、覆盖开发版或强制启用已禁用的插件。', 'foot'))

        layout.addWidget(panel)
        layout.addStretch()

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
        self.version.setText(f"内置 v{info['version']} · 本机 " + ('v' + info['current'] if info['current'] else '未安装'))
        self.digest.setText('内容指纹  ' + info['digest'])
        self.install.setText('升级插件' if info['current'] else '安装插件')
        self.install.setEnabled(info['upgrade'])
        notes = {'pending': '请在 Orca 中核对并重新授权插件。', 'disabled': '插件已禁用，请在 Orca 中手动启用。',
                 'missing': '已找到 Orca，可以安装内置插件。'}
        self.note(notes.get(info['status'], '有新版本可用。' if info['upgrade'] else '本机版本已核对。插件状态 ' + str(info['status'])))

    def install_plugin(self):
        info = self.review
        if not info or not info['upgrade']:
            return
        answer = QMessageBox.question(self, '确认信任并安装',
            f"Orca Toolkit v{info['version']}\n{info['digest']}\n\n允许插件以当前用户权限运行本机代码、"
            "访问文件和网络并显示系统通知？升级会替换已安装的插件文件。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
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
            assert window.app.rules == {'sample_status': 'summary'}
            window.connect_service()
            assert not window.app.rules
            window.close()
            return 0
        return qt.exec()


if __name__ == '__main__':
    sys.exit(main())
