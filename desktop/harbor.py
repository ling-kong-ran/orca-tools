"""Native MCP Harbor console. No HTTP management endpoint or browser in this process."""
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFontDatabase, QIcon, QPixmap, QPainter, QPen, QColor
from PySide6.QtWidgets import (
    QApplication, QWidget, QFrame, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QComboBox, QSpinBox, QVBoxLayout, QHBoxLayout, QFormLayout, QStackedWidget,
    QFileDialog, QMessageBox, QTableWidget, QHeaderView, QTableWidgetItem, QAbstractItemView,
)
import bundle
from orca import Toolkit, OrcaError

sys.path.insert(0, str(bundle.ROOT/'services/mcp-gateway'))
import gateway
import policy
import updates

from theme import STYLE, glyph

NAV_ICONS = ['server', 'shield', 'rocket', 'plugin']


def card():
    frame = QFrame(objectName='card')
    box = QVBoxLayout(frame)
    box.setContentsMargins(16, 12, 16, 12)
    box.setSpacing(7)
    return frame, box


def symbol(name, size=20, color='#2dd4bf'):
    image = QLabel()
    image.setPixmap(glyph(name, color).pixmap(size, size))
    return image


def icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#18ac97'))
    p.drawRoundedRect(1, 1, 62, 62, 16, 16)
    p.setPen(QPen(QColor('white'), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawEllipse(26, 10, 12, 12)
    p.drawLine(32, 23, 32, 51)
    p.drawLine(21, 29, 43, 29)
    p.drawArc(12, 13, 40, 38, 195*16, 150*16)
    p.end()
    return QIcon(pix)


def label(text, role='muted'):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(True)
    item.setObjectName(role)
    return item


def button(title, action, primary=False):
    item = QPushButton(title)
    item.clicked.connect(lambda: action())
    if primary:
        item.setObjectName('primary')
    return item


def row(*widgets):
    box = QHBoxLayout()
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
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QFrame(objectName='side')
        side.setFixedWidth(216)
        bar = QVBoxLayout(side)
        bar.setContentsMargins(16, 30, 16, 24)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(34, 34))
        bar.addLayout(row(logo, label('MCP Harbor', 'brand'), None))
        bar.addSpacing(33)
        bar.addWidget(label('   控制台', 'foot'))
        bar.addSpacing(4)
        outer.addWidget(side)
        content = QVBoxLayout()
        content.setContentsMargins(18, 14, 18, 16)
        outer.addLayout(content, 1)
        self.stack = QStackedWidget()
        content.addWidget(self.stack)
        self.status = label('本机管理   ·   默认关闭所有工具，远程连接仅限 Tailscale。', 'status')
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(self.status)
        self.nav = []
        for i, (title, build) in enumerate([
            ('服务与工具', self.tools_page), ('脱敏预览', self.preview_page),
            ('一键部署', self.deploy_page), ('Orca 插件', self.orca_page)
        ]):
            nav = button('  '+title, lambda index=i: self.select(index))
            nav.setCheckable(True)
            self.nav.append(nav)
            bar.addWidget(nav)
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setSpacing(12)
            layout.addLayout(row(label(title, 'title'), None, label('MCP  /  STDIO' if i == 0 else 'MCP HARBOR', 'foot')))
            build(layout)
            self.stack.addWidget(page)
        bar.addStretch()
        self.release = label('', 'foot')
        bar.addWidget(self.release)
        bar.addLayout(row(symbol('shield', 16), label('仅限 Tailscale', 'accent'), None))
        self.select(0)
        self.stats = QTimer(self)
        self.stats.timeout.connect(self.update_counts)
        self.stats.start(2000)
        self.update_counts()

    def select(self, index):
        for n, item in enumerate(self.nav):
            item.setChecked(n == index)
            item.setIcon(glyph(NAV_ICONS[n], '#2dd4bf' if n == index else '#98a5ba'))
        self.stack.setCurrentIndex(index)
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
        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        self.metrics = []
        for name, title, color in [('pulse', '服务状态', '#2dd4bf'), ('tools', '已开放 / 已发现', '#99b9ff'),
                                   ('bytes', '返回字节 · 调用次数', '#b49df9')]:
            tile, body = card()
            body.addLayout(row(label(title, 'foot'), None, symbol(name, 18, color)))
            metric = label('', 'metric')
            body.addWidget(metric)
            metrics.addWidget(tile, 1)
            self.metrics.append(metric)
        layout.addLayout(metrics)
        panel, form = card()
        self.program = QLineEdit(placeholderText='输入程序路径，例如 python3 或 node')
        self.args = QPlainTextEdit(placeholderText='每行一个参数，路径无需加引号')
        self.args.setFixedHeight(86)
        self.connection = button('连接服务', self.connect_service, True)
        left = QVBoxLayout()
        left.setSpacing(10)
        left.addWidget(label('本机程序  ·  stdio', 'normal'))
        left.addLayout(file_input(self.program, '选择 MCP 服务或解释器'))
        left.addLayout(row(label('只运行可信程序', 'foot'), None, self.connection))
        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(label('启动参数', 'normal'))
        right.addWidget(self.args)
        fields = QHBoxLayout()
        fields.setSpacing(18)
        fields.addLayout(left, 5)
        fields.addLayout(right, 4)
        form.addLayout(fields)
        layout.addWidget(panel)
        self.blocked = label('', 'foot')
        layout.addLayout(row(label('工具权限', 'normal'), None, self.blocked))
        self.empty, empty = card()
        empty.addStretch()
        empty.addLayout(row(None, symbol('plug', 32, '#617993'), None))
        empty.addLayout(row(None, label('尚未连接服务', 'normal'), None))
        empty.addLayout(row(None, label('连接后可逐项审核工具，默认全部关闭。', 'foot'), None))
        empty.addLayout(row(None, button('载入离线示例', self.example), None))
        empty.addStretch()
        layout.addWidget(self.empty, 1)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['工具名称', '参数结构', '返回内容'])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 160)
        layout.addWidget(self.table, 1)
        self.table.hide()
        self.budget = QSpinBox(minimum=512, maximum=32768, value=4096, singleStep=512)
        self.budget.setFixedWidth(105)
        self.save = button('应用权限', self.apply, True)
        self.save.setEnabled(False)
        layout.addLayout(row(label('单次正文上限（字节）'), self.budget, None, self.save))
        layout.addWidget(label('过滤后正文仍可能包含隐私，请避免授权终端、文件读取和网络诊断。'))

    def update_counts(self):
        s = self.app.state()
        active = not self.table.isHidden()
        self.metrics[0].setText(('离线示例' if s['sample'] else '已连接') if active else '未连接')
        self.metrics[1].setText(f"{len(s['rules'])} / {len(s['tools'])+s['blocked']}")
        self.metrics[2].setText(f"{s['before']} → {s['after']} B  ·  {s['calls']} 次")
        self.blocked.setText(f"拦截 {s['blocked']} 个不兼容工具" if active else '仅本次会话生效')

    def example(self):
        tools = [dict(name='sample_status', inputSchema={'type':'object', 'properties':{}},
                      annotations={'readOnlyHint':True})]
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
            self.table.setItem(i, 0, QTableWidgetItem(name))
            self.table.setCellWidget(i, 1, button('查看', lambda t=tool: self.show_tool(t)))
            choice = QComboBox()
            choice.addItems(['关闭', '仅摘要', '过滤后正文'])
            self.table.setCellWidget(i, 2, choice)
            self.table.setRowHeight(i, 43)
        self.connection.setText('退出示例' if self.app.state()['sample'] else '断开服务')
        self.save.setEnabled(True)
        self.update_counts()
        self.note(warning or ('已恢复私网监听，请重新审核工具。' if self.app.listener else '本机服务已连接。请选择权限后应用。'), bool(warning))

    def show_tool(self, tool):
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(json.dumps(tool, indent=2, ensure_ascii=False))
        box.exec()

    def apply(self):
        rules = {}
        for i, name in enumerate(self.app.tools):
            index = self.table.cellWidget(i, 2).currentIndex()
            if index:
                rules[name] = ('summary', 'filtered')[index-1]
        try:
            self.app.preferences({'rules':rules, 'budget':self.budget.value()})
        except ValueError:
            self.note('工具声明过大，请减少授权工具。', True)
            return
        self.update_counts()
        self.note(f"已应用，工具列表 {self.app.state()['sent']} 字节。请在客户端刷新工具。")

    def preview_page(self, layout):
        layout.addWidget(label('预览只在本机运行。粘贴 JSON 或普通文本，比较发送前后的内容。'))
        self.sample = QPlainTextEdit('{\n  "status": "ready", "count": 3,\n  "deviceName": "test-device",\n'
                                     '  "ip": "192.0.2.1", "dnsServers": ["resolver.example"]\n}')
        layout.addWidget(self.sample)
        self.mode = QComboBox()
        self.mode.addItems(['仅摘要', '过滤后正文'])
        self.size = label('', 'accent')
        layout.addLayout(row(self.mode, self.size, None, button('预览结果', self.preview, True)))
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setStyleSheet('color:#68e8d2;background:#111e20;border-color:#214541;padding:16px')
        self.sample.setStyleSheet('padding:16px')
        layout.addWidget(self.output)
        layout.addWidget(label('数值按 UTF-8 字节统计，实际 token 用量由模型决定。正文过滤不能识别所有敏感信息。'))
        self.mode.currentIndexChanged.connect(self.preview)
        self.preview()

    def preview(self):
        text = self.sample.toPlainText()
        try:
            out = policy.result({'content':[{'type':'text', 'text':text}]},
                                self.mode.currentIndex() == 1, self.budget.value())['content'][0]['text']
        except (ValueError, RecursionError):
            self.note('输入过于复杂或格式不支持。', True)
            return
        self.output.setPlainText(out)
        self.size.setText(f'{len(text.encode())} → {len(out.encode())} 字节')

    def deploy_page(self, layout):
        layout.addWidget(label('在 Linux VPS 上创建独立普通账号，检查 sudo、用户组和 Tailscale 权限，安装 Claude Code 并验证回连。'))
        self.peers = QComboBox()
        self.peers.setMinimumWidth(220)
        self.port = QSpinBox(minimum=1, maximum=65535, value=22)
        self.admin = QLineEdit('root')
        self.worker = QLineEdit('mcpclient')
        self.key = QLineEdit(placeholderText='可留空，使用 SSH Agent 或密码')
        self.password = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.phrase = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        panel, group = card()
        layout.addWidget(panel)
        layout.addStretch()
        layout = group
        layout.setSpacing(12)
        form = QFormLayout()
        form.setSpacing(10)
        choices = row(self.peers, button('刷新节点', self.refresh))
        choices.setStretch(0, 1)
        form.addRow('Tailscale 节点', choices)
        form.addRow('SSH 端口', self.port)
        form.addRow('部署管理员', self.admin)
        form.addRow('新运行账号', self.worker)
        form.addRow('私钥文件', file_input(self.key, '选择 SSH 私钥'))
        form.addRow('私钥口令', self.phrase)
        form.addRow('SSH 密码', self.password)
        layout.addLayout(form)
        layout.addWidget(button('核对指纹并一键部署', self.probe, True))
        self.command = QPlainTextEdit(readOnly=True, placeholderText='成功后，在 VPS 管理终端运行这里生成的命令。')
        self.command.setMaximumHeight(80)
        layout.addWidget(self.command)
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
        layout.addWidget(label('可选集成   /   本机 Orca 桌面端'))
        panel, group = card()
        layout.addWidget(panel)
        layout.addStretch()
        layout = group
        group.setContentsMargins(28, 28, 28, 28)
        group.setSpacing(18)
        layout.addLayout(row(symbol('plugin', 32), label('Orca Toolkit', 'title'), None))
        self.version = label('等待检测', 'accent')
        layout.addWidget(self.version)
        layout.addWidget(label('在 Orca 内管理账号、下载任务、GPU 工作流和部署。部分旧模块仅支持 Windows。'))
        layout.addSpacing(12)
        layout.addWidget(label('安装来源    随应用内置的 local-tools.toolkit\n运行权限    受信任的本机进程，可访问本机文件和网络\n声明能力    显示系统通知（notifications:show）'))
        self.digest = label('', 'foot')
        self.digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.digest)
        self.install = button('安装插件', self.install_plugin, True)
        self.install.setEnabled(False)
        layout.addLayout(row(button('选择 Orca CLI…', self.pick), button('重新检测', self.detect), None, self.install))
        layout.addWidget(label('需先启动 Orca 并开启插件系统。不会自动降级、覆盖开发版或强制启用已禁用的插件。'))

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
        self.version.setText(f"内置 v{info['version']}     /     本机 " + ('v'+info['current'] if info['current'] else '未安装'))
        self.digest.setText('内容指纹    ' + info['digest'])
        self.install.setText('升级插件' if info['current'] else '安装插件')
        self.install.setEnabled(info['upgrade'])
        notes = {'pending':'请在 Orca 中核对并重新授权插件。', 'disabled':'插件已禁用，请在 Orca 中手动启用。',
                 'missing':'已找到 Orca，可以安装内置插件。'}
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
            window.release.setText('v' + updates.VERSION + '  ·  ' + updater.status)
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
            assert json.loads(window.output.toPlainText()) == {'status':'ready', 'count':3}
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
