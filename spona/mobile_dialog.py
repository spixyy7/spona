import io
import math
import os
import time
from pathlib import Path

import qrcode
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .dialogs import StyledDialog
from .mobile import NetworkMonitor, Receiver
from .theme import ACCENT, ACCENT_TINT


class MobileDialog(StyledDialog):
    paired = Signal(str)

    def __init__(self, parent):
        super().__init__("Phone sharing", parent, 440)
        self.setModal(False)
        self.owner = parent
        self.setWindowTitle("Spona  ·  Phones")
        home = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local")) / "Spona" / "Mobile"
        self.paired.connect(self.show_paired, Qt.ConnectionType.QueuedConnection)
        self.paired_key = None
        self.receiver = Receiver(home, parent._folder, self.paired.emit)
        self.monitor = NetworkMonitor(self.receiver)
        self.monitor.start()
        self.previous = None
        self.displayed = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        title = QLabel("Phone sharing")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        self.networks = QLabel("Detecting networks…")
        self.networks.setWordWrap(True)
        layout.addWidget(self.networks)
        self.success = QLabel()
        self.success.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.success.setStyleSheet(
            f"color: {ACCENT}; background: {ACCENT_TINT}; border-radius: 8px; "
            "font-size: 16px; font-weight: 600; padding: 12px;"
        )
        layout.addWidget(self.success)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.phones = QVBoxLayout()
        layout.addLayout(self.phones)
        self.code = QLabel()
        self.code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.code)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        pair = QPushButton("Show one-time QR code")
        pair.setObjectName("primary")
        pair.clicked.connect(self.pair)
        layout.addWidget(pair)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.copy = QPushButton("Copy last text")
        self.copy.clicked.connect(self.copy_text)
        layout.addWidget(self.copy)
        forget = QPushButton("Disconnect all phones")
        forget.clicked.connect(self.forget)
        layout.addWidget(forget)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    def copy_text(self):
        if self.receiver.text:
            self.owner._set_clipboard_text(self.receiver.text, "mobile")

    def show_paired(self, key):
        if self.receiver.expires or key not in self.receiver.tokens:
            return
        self.paired_key = key
        self.refresh()
        self.owner._notify(f"✓ Upareno  ·  {key[:8]}", "ok", 4000)

    def pair(self):
        routes = self.monitor.active
        if not routes:
            QMessageBox.information(self, "Spona", "Connect to Wi-Fi, Ethernet or Tailscale and try again.")
            return
        self.paired_key = None
        self.receiver.invite(self.receiver.candidates())
        self.refresh()

    def draw_code(self, hosts):
        code = qrcode.QRCode(box_size=4, border=4)
        code.add_data("spona1|" + ",".join(hosts) + "|" + self.receiver.pin.hex() + "|" + self.receiver.code.hex())
        data = io.BytesIO()
        code.make_image().save(data, format="PNG")
        pixmap = QPixmap()
        pixmap.loadFromData(data.getvalue())
        self.code.setPixmap(pixmap)

    def remove_phone(self, key):
        if QMessageBox.question(self, "Spona", f"Disconnect phone {key[:8]}?") == QMessageBox.StandardButton.Yes:
            self.receiver.forget(key)
            self.refresh()

    def forget(self):
        if QMessageBox.question(self, "Spona", "Revoke access for all phones?") == QMessageBox.StandardButton.Yes:
            self.receiver.revoke()
            self.refresh()

    def refresh(self):
        receiver = self.receiver
        active = self.monitor.active
        names = list(dict.fromkeys(active.values()))
        summary = "Automatic   ·   " + ("  +  ".join(names) or "Waiting for a network")
        if self.monitor.failed:
            summary += "\nUnavailable: " + ", ".join(self.monitor.failed)
        if receiver.last_route:
            summary += "\nLast transfer via " + receiver.last_route
        self.networks.setText(summary)
        while not receiver.arrivals.empty():
            path = receiver.arrivals.get()
            if path is None:
                if receiver.text:
                    self.owner._notify("Text received  ·  Open Phones to copy", "ok")
            elif path.is_file() and path.parent == self.owner._folder():
                busy = self.owner._fullscreen is not None and self.owner._fullscreen.marker_active()
                self.owner._gallery.add_batch([(str(path), None)], select=not busy)
                if not busy:
                    self.owner._show_paths([str(path)], flash=True)
                self.owner._notify(f"From phone  ·  {path.name}", "ok")
        current = receiver.tokens
        if self.previous != current:
            self.previous = current
            while self.phones.count():
                self.phones.takeAt(0).widget().deleteLater()
            for key, selected in current.items():
                box = QCheckBox("Phone   " + key[:8])
                box.setChecked(selected)
                box.toggled.connect(lambda selected, k=key: receiver.select(k, selected))
                row = QWidget()
                layout = QHBoxLayout(row)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.addWidget(box, 1)
                remove = QPushButton("Forget")
                remove.clicked.connect(lambda checked=False, k=key: self.remove_phone(k))
                layout.addWidget(remove)
                self.phones.addWidget(row)
        if self.paired_key not in current:
            self.paired_key = None
        self.success.setVisible(self.paired_key is not None)
        if self.paired_key:
            self.success.setText(f"✓ Upareno  ·  {self.paired_key[:8]}")
            self.note.setText("Sharing enabled for this phone." if current[self.paired_key] else
                              "Check the matching phone ID below to allow sharing.")
        else:
            self.success.clear()
            self.note.setText("Scan the QR code in Spona and check the matching phone ID. Only checked phones can send.")
        seconds = max(0, math.ceil(receiver.expires - time.monotonic()))
        visible = bool(seconds and active)
        self.code.setVisible(visible)
        if visible:
            current_code = (self.receiver.code, self.receiver.candidates())
            if current_code != self.displayed:
                self.draw_code(current_code[1])
                self.displayed = current_code
        else:
            self.displayed = None
            self.code.clear()
        if seconds and active:
            self.status.setText(f"Expires in {seconds // 60}:{seconds % 60:02}")
        else:
            ready = "" if self.paired_key else "Ready to pair"
            self.status.setText(receiver.status or (ready if active else "Checking again automatically…"))
        self.status.setVisible(bool(self.status.text()))
        self.preview.setText((receiver.text or "")[:120])
        self.copy.setEnabled(bool(receiver.text))
        if self.isVisible():
            self.adjustSize()

    def hideEvent(self, event):
        self.receiver.expires = 0
        super().hideEvent(event)
