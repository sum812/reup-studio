"""Tắt máy sau khi chạy xong (đa nền tảng). Trả None nếu OK, chuỗi lỗi nếu fail."""
import subprocess
import sys

import procutil


def poweroff():
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["shutdown", "/s", "/t", "0"], **procutil.spawn_kwargs())
        elif sys.platform == "darwin":
            subprocess.Popen(
                ["osascript", "-e", 'tell app "System Events" to shut down'])
        else:
            # Linux desktop: systemctl poweroff đi qua logind (thường khỏi cần sudo).
            r = subprocess.run(["systemctl", "poweroff"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                subprocess.Popen(["shutdown", "-h", "now"])
        return None
    except Exception as ex:  # noqa: BLE001
        return str(ex)
