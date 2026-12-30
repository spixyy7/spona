import io
import os
import threading
import time
from pathlib import Path

import qrcode
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from .dialogs import StyledDialog
from .mobile import Receiver, Server, addresses


class MobileDialog(StyledDialog):
    def __init__(self, parent):
        super().__init__("Phone sharing", parent, 440)
        self.setModal(False)
        self.owner = parent
        self.setWindowTitle("Spona  ·  Phones")
        home = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local")) / "Spona" / "Mobile"
        self.receiver = Receiver(home, parent._folder)
        self.servers = {}
        self.previous = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        title = QLabel("Phone sharing")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        note = QLabel("Choose networks, scan the code in Spona and check the matching phone ID. Only checked phones can send.")
        note.setWordWrap(True)
        layout.addWidget(note)
        for name, host in addresses():
            box = QCheckBox(f"{name}    {host}")
            layout.addWidget(box)
            box.toggled.connect(lambda active, h=host, b=box: self.toggle(h, b, active))
            saved = parent._settings.get("mobile_networks", [])
            if name in saved:
                box.setChecked(True)
            box.setProperty("network", name)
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

    def toggle(self, host, box, active):
        self.receiver.expires = 0
        if active:
            try:
                server = Server(host, self.receiver)
                server.start()
                self.servers[host] = server
            except OSError:
                box.setChecked(False)
                QMessageBox.warning(self, "Spona", "Address unavailable. Close any other receiver and try again.")
        elif host in self.servers:
            server = self.servers.pop(host)
            threading.Thread(target=self.stop, args=(server,), daemon=True).start()
        if box.property("network"):
            names = [b.property("network") for b in self.findChildren(QCheckBox) if b.property("network") and b.isChecked()]
            self.owner._settings.set("mobile_networks", names)

    @staticmethod
    def stop(server):
        server.shutdown()
        server.server_close()

    def pair(self):
        if not self.servers:
            QMessageBox.information(self, "Spona", "Select at least one network first.")
            return
        code = qrcode.QRCode(box_size=4, border=4)
        code.add_data(self.receiver.invite(list(self.servers)))
        data = io.BytesIO()
        code.make_image().save(data, format="PNG")
        pixmap = QPixmap()
        pixmap.loadFromData(data.getvalue())
        self.code.setPixmap(pixmap)
        self.refresh()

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
            for key, active in current.items():
                box = QCheckBox("Phone   " + key[:8])
                box.setChecked(active)
                box.toggled.connect(lambda selected, k=key: receiver.select(k, selected))
                row = QWidget()
                layout = QHBoxLayout(row)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.addWidget(box, 1)
                remove = QPushButton("Forget")
                remove.clicked.connect(lambda checked=False, k=key: self.remove_phone(k))
                layout.addWidget(remove)
                self.phones.addWidget(row)
        seconds = max(0, int(receiver.expires - time.monotonic()))
        self.code.setVisible(bool(seconds))
        if not seconds:
            self.code.clear()
        self.status.setText(f"Expires in {seconds // 60}:{seconds % 60:02}" if seconds else
                            receiver.status or f"Listening on {len(self.servers)} networks")
        self.preview.setText((receiver.text or "")[:120])
        self.copy.setEnabled(bool(receiver.text))
        if self.isVisible():
            self.adjustSize()

    def hideEvent(self, event):
        self.receiver.expires = 0
        super().hideEvent(event)
