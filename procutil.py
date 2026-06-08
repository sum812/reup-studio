"""Tiện ích chung cho subprocess: ẩn cửa sổ console (ffmpeg) trên Windows.

Khi app GUI chạy bằng PyInstaller --windowed, mỗi lần gọi ffmpeg.exe sẽ bật một
cửa sổ console đen rồi đóng -> khó chịu. spawn_kwargs() trả về creationflags +
startupinfo để ẩn hẳn. Trên Linux/macOS trả về {} (không ảnh hưởng).
"""
import os
import subprocess
import threading


def spawn_kwargs():
    if os.name != "nt":
        return {}
    kwargs = {}
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if create_no_window:
        kwargs["creationflags"] = create_no_window
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    startf_flag = getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
    sw_hide = getattr(subprocess, "SW_HIDE", 0)
    if startupinfo_cls is not None and startf_flag:
        info = startupinfo_cls()
        info.dwFlags |= startf_flag
        info.wShowWindow = sw_hide
        kwargs["startupinfo"] = info
    return kwargs


class ProcReg:
    """Theo dõi các tiến trình con (ffmpeg) đang chạy để HỦY tức thì.

    Vấn đề cũ: subprocess.run() chặn cho tới khi ffmpeg xong; bấm 'Hủy' chỉ
    bật cờ nên phải đợi hết video đang dở. ProcReg.run() chạy bằng Popen và
    đăng ký tiến trình; cancel() kill ngay toàn bộ -> hủy gần như tức thì.
    """

    def __init__(self):
        self._procs = set()
        self._lock = threading.Lock()
        self.cancelled = False

    def run(self, cmd, capture_output=False, text=False, check=False, **kwargs):
        """Như subprocess.run nhưng kill được. Trả về CompletedProcess.

        Nếu đã cancel trước khi chạy -> trả ngay (returncode=-9), không spawn.
        """
        if capture_output:
            kwargs.setdefault("stdout", subprocess.PIPE)
            kwargs.setdefault("stderr", subprocess.PIPE)
        empty = "" if text else b""
        with self._lock:
            if self.cancelled:
                return subprocess.CompletedProcess(cmd, -9, empty, empty)
            p = subprocess.Popen(cmd, text=text, **kwargs)
            self._procs.add(p)
        try:
            out, err = p.communicate()
        finally:
            with self._lock:
                self._procs.discard(p)
        res = subprocess.CompletedProcess(cmd, p.returncode, out, err)
        if check and p.returncode:
            raise subprocess.CalledProcessError(p.returncode, cmd, out, err)
        return res

    def cancel(self):
        with self._lock:
            self.cancelled = True
            procs = list(self._procs)
        for p in procs:
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass
