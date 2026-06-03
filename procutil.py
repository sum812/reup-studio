"""Tiện ích chung cho subprocess: ẩn cửa sổ console (ffmpeg) trên Windows.

Khi app GUI chạy bằng PyInstaller --windowed, mỗi lần gọi ffmpeg.exe sẽ bật một
cửa sổ console đen rồi đóng -> khó chịu. spawn_kwargs() trả về creationflags +
startupinfo để ẩn hẳn. Trên Linux/macOS trả về {} (không ảnh hưởng).
"""
import os
import subprocess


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
