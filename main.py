"""ZeroLink: a desktop video/audio downloader built on yt-dlp."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QNetworkProxyFactory
from PySide6.QtWidgets import QApplication

from zero.single import SingleInstance
from zero.ui import theme
from zero.ui.main_window import MainWindow


def main() -> int:
    if sys.platform == "win32":
        try:  # own taskbar icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ZeroLink.App")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("ZeroLink")
    app.setOrganizationName("ZeroLink")
    shot = os.environ.get("ZERO_SELFTEST")  # build check: save screenshots of open windows and exit
    single = SingleInstance()
    if not shot and not single.acquire():
        return 0
    QNetworkProxyFactory.setUseSystemConfiguration(True)
    theme.apply(app)
    win = MainWindow()
    single.raise_requested.connect(win.bring_to_front)
    win.show()
    if shot:
        from PySide6.QtCore import QTimer

        def snap():
            for i, w in enumerate(w for w in app.topLevelWidgets() if w.isVisible()):
                w.grab().save(f"{shot}-{i}.png")
            app.exit(0)
        QTimer.singleShot(5000, snap)
    code = app.exec()
    single.release()
    return code


if __name__ == "__main__":
    sys.exit(main())
