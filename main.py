"""ReupStudio - Quy trình re-upload: tải MP3+thumbnail, rồi dựng lại video.

Điểm khởi động ứng dụng GUI (PySide6, 2 tab).
"""
import sys

from PySide6.QtWidgets import QApplication

from ui import MainWindow


class _NullTextIO:
    """Stream giả cho app GUI trên Windows khi chạy không có console."""

    encoding = "utf-8"

    def write(self, data):
        return len(data or "")

    def flush(self):
        return None

    def isatty(self):
        return False


def _ensure_stdio():
    if sys.stdout is None:
        sys.stdout = _NullTextIO()
    if sys.stderr is None:
        sys.stderr = _NullTextIO()


def main():
    _ensure_stdio()
    app = QApplication(sys.argv)
    app.setApplicationName("ReupStudio")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
