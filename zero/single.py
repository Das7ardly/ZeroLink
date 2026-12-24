"""One running ZeroLink per data folder: two would write to the same queue and partial files."""
from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QDir, QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .paths import IS_WINDOWS, data_dir


class SingleInstance(QObject):
    raise_requested = Signal()  # someone started ZeroLink again

    def __init__(self, parent=None):
        super().__init__(parent)
        key = hashlib.sha256(os.path.normcase(str(data_dir().resolve())).encode()).hexdigest()[:16]
        self.name = f"zerolink-{key}"
        # The lock lives in this PC's temp folder, so a portable copy on a USB stick that was
        # pulled out isn't blocked on the next PC. A crashed copy's lock is ignored by Qt.
        self.lock = QLockFile(QDir(QDir.tempPath()).filePath(self.name + ".lock"))
        self.lock.setStaleLockTime(0)
        self.server: QLocalServer | None = None

    def acquire(self) -> bool:
        """True if this is the only copy. Otherwise the running one is asked to show its window."""
        if not self.lock.tryLock(100):
            if self._ask_running_copy():
                return False
            if not self.lock.tryLock(5000):  # it may be closing right now
                return False
        QLocalServer.removeServer(self.name)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(self.name)
        return True

    def release(self):
        if self.server:
            self.server.close()
        self.lock.unlock()

    def _ask_running_copy(self) -> bool:
        if IS_WINDOWS:
            try:  # let the running copy come to the front
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            except Exception:
                pass
        s = QLocalSocket()
        s.connectToServer(self.name)
        ok = s.waitForConnected(1000)
        s.disconnectFromServer()
        return ok

    def _connected(self):
        while s := self.server.nextPendingConnection():
            s.disconnected.connect(s.deleteLater)
            s.disconnectFromServer()
        self.raise_requested.emit()
