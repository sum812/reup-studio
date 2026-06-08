"""Giao diện PySide6 cho ReupStudio (2 tab: Tải MP3+thumbnail / Dựng video)."""
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from downloader import DownloadWorker, ListWorker
from video_builder import VideoBuildWorker, pair_files

SORT_OPTIONS = [
    ("Mới nhất", "newest"),
    ("Phổ biến (nhiều view)", "popular"),
    ("Cũ nhất", "oldest"),
]
COOKIE_OPTIONS = [
    ("Chrome", "chrome"), ("Firefox", "firefox"), ("Edge", "edge"),
    ("Brave", "brave"), ("Chromium", "chromium"), ("Không dùng cookie", ""),
]
WORKER_OPTIONS = [("1 luồng", 1), ("2 luồng", 2), ("3 luồng", 3), ("4 luồng", 4)]
SONG_OPTIONS = [("Không chèn", 0), ("1 bài", 1), ("2 bài", 2),
                ("3 bài", 3), ("4 bài", 4), ("5 bài", 5)]
# Hiệu ứng động (Tab 2). "wave" = sóng nhạc (góc dưới phải).
EFFECT_OPTIONS = [
    ("wave", "Sóng nhạc (góc dưới phải)"),
    ("snow", "Tuyết rơi"),
    ("leaves", "Lá bay"),
    ("sparkle", "Sao lấp lánh"),
    ("bokeh", "Đốm sáng"),
    ("rain", "Mưa rơi"),
    ("notes", "Nốt nhạc bay"),
]


def _log_view():
    v = QPlainTextEdit()
    v.setReadOnly(True)
    v.setMinimumHeight(170)
    v.setFont(QFont("monospace", 10))
    v.setStyleSheet("QPlainTextEdit{background:#111;color:#d6d6d6;border:1px solid #333;}")
    return v


def _append(view, text):
    view.appendPlainText(text)
    view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())


class ShutdownDialog(QDialog):
    """Đếm ngược trước khi tắt máy; người dùng có thể HỦY để giữ máy bật."""

    def __init__(self, parent, seconds=60):
        super().__init__(parent)
        self.setWindowTitle("Tự tắt máy")
        self.setModal(True)
        self.remaining = int(seconds)
        lay = QVBoxLayout(self)
        self.lbl = QLabel()
        self.lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl)
        btn = QPushButton("Hủy tắt máy (giữ máy bật)")
        btn.setMinimumHeight(36)
        btn.clicked.connect(self.reject)
        lay.addWidget(btn)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        self._refresh()

    def _refresh(self):
        self.lbl.setText(f"✅ Đã xong. Máy sẽ TẮT sau {self.remaining}s.")

    def _tick(self):
        self.remaining -= 1
        if self.remaining <= 0:
            self._timer.stop()
            self.accept()
        else:
            self._refresh()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ReupStudio - Tải MP3+thumbnail & Dựng video")
        self.resize(820, 820)
        self.list_worker = None
        self.dl_worker = None
        self.build_worker = None
        self.sort_mode = "newest"
        self.dl_dir = os.path.join(os.getcwd(), "downloads")
        self.in_dir = ""
        self.out_dir = os.path.join(os.getcwd(), "videos")
        self.music_dir = ""

        tabs = QTabWidget()
        tabs.addTab(self._build_tab1(), "1 · Tải MP3 + thumbnail")
        tabs.addTab(self._build_tab2(), "2 · Dựng video")
        self.setCentralWidget(tabs)

    # ================================================================= #
    # TAB 1: Tải MP3 + thumbnail
    # ================================================================= #
    def _build_tab1(self):
        w = QWidget()
        root = QVBoxLayout(w)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)

        root.addWidget(QLabel("URL kênh YouTube:"))
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.youtube.com/@channelABC")
        root.addWidget(self.url_input)

        row = QHBoxLayout()
        row.addWidget(QLabel("Sắp xếp:"))
        self.sort_combo = QComboBox()
        for label, _ in SORT_OPTIONS:
            self.sort_combo.addItem(label)
        row.addWidget(self.sort_combo)
        row.addSpacing(10)
        row.addWidget(QLabel("Cookie:"))
        self.cookie_combo = QComboBox()
        for label, _ in COOKIE_OPTIONS:
            self.cookie_combo.addItem(label)
        row.addWidget(self.cookie_combo)
        row.addSpacing(10)
        self.fetch_btn = QPushButton("🔎  Lấy danh sách")
        self.fetch_btn.clicked.connect(self.fetch_list)
        row.addWidget(self.fetch_btn)
        row.addStretch(1)
        root.addLayout(row)

        sel = QHBoxLayout()
        self.select_label = QLabel("Chọn video để tải:")
        sel.addWidget(self.select_label)
        sel.addStretch(1)
        self.check_all_btn = QPushButton("Chọn tất cả")
        self.check_all_btn.clicked.connect(lambda: self._set_all_checks(True))
        self.uncheck_all_btn = QPushButton("Bỏ chọn")
        self.uncheck_all_btn.clicked.connect(lambda: self._set_all_checks(False))
        for b in (self.check_all_btn, self.uncheck_all_btn):
            b.setEnabled(False)
            sel.addWidget(b)
        root.addLayout(sel)

        self.video_list = QListWidget()
        self.video_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.video_list.setMinimumHeight(150)
        self.video_list.itemChanged.connect(self._update_selected_count)
        root.addWidget(self.video_list, 2)

        outr = QHBoxLayout()
        outr.addWidget(QLabel("Lưu vào:"))
        self.dl_label = QLineEdit(self.dl_dir)
        self.dl_label.setReadOnly(True)
        outr.addWidget(self.dl_label, 1)
        b = QPushButton("Chọn...")
        b.clicked.connect(self._choose_dl_dir)
        outr.addWidget(b)
        outr.addWidget(QLabel("Số luồng:"))
        self.dl_workers = QComboBox()
        for label, _ in WORKER_OPTIONS:
            self.dl_workers.addItem(label)
        self.dl_workers.setCurrentIndex(2)
        outr.addWidget(self.dl_workers)
        root.addLayout(outr)

        br = QHBoxLayout()
        self.download_btn = QPushButton("⬇  Tải video đã chọn (MP3 + thumbnail)")
        self.download_btn.setMinimumHeight(36)
        self.download_btn.clicked.connect(self.start_download)
        br.addWidget(self.download_btn, 2)
        self.dl_cancel = QPushButton("Hủy")
        self.dl_cancel.setEnabled(False)
        self.dl_cancel.clicked.connect(lambda: self._cancel(self.dl_worker, self.dl_cancel))
        br.addWidget(self.dl_cancel, 1)
        root.addLayout(br)

        self.dl_shutdown = QCheckBox("Tự tắt máy khi tải xong (chỉ khi thành công)")
        root.addWidget(self.dl_shutdown)

        self.dl_progress = QProgressBar()
        self.dl_progress.setFormat("%v / %m video")
        root.addWidget(self.dl_progress)
        root.addWidget(QLabel("Log:"))
        self.dl_log = _log_view()
        root.addWidget(self.dl_log, 2)
        return w

    def _choose_dl_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu", self.dl_dir)
        if p:
            self.dl_dir = p
            self.dl_label.setText(p)

    def fetch_list(self):
        url = self.url_input.text().strip()
        if not url:
            _append(self.dl_log, "⚠ Vui lòng nhập URL kênh YouTube.")
            return
        sort_mode = SORT_OPTIONS[self.sort_combo.currentIndex()][1]
        cookies = COOKIE_OPTIONS[self.cookie_combo.currentIndex()][1]
        self.dl_log.clear()
        self.video_list.clear()
        self._set_listing(True)
        _append(self.dl_log, "Đang lấy danh sách video...")
        self.list_worker = ListWorker(url, sort_mode, cookies_browser=cookies)
        self.list_worker.log.connect(lambda m: _append(self.dl_log, m))
        self.list_worker.listed.connect(self.populate_list)
        self.list_worker.failed.connect(self.on_list_failed)
        self.list_worker.start()

    def populate_list(self, entries):
        self.sort_mode = SORT_OPTIONS[self.sort_combo.currentIndex()][1]
        self.video_list.blockSignals(True)
        self.video_list.clear()
        for i, e in enumerate(entries, 1):
            title = e.get("title") or e.get("id") or "video"
            views = e.get("view_count")
            label = f"{i:>3}. {title}"
            if self.sort_mode == "popular" and views:
                label += f"   ({views:,} view)"
            it = QListWidgetItem(label)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setData(Qt.UserRole, e)
            self.video_list.addItem(it)
        self.video_list.blockSignals(False)
        self._set_listing(False)
        self.check_all_btn.setEnabled(True)
        self.uncheck_all_btn.setEnabled(True)
        _append(self.dl_log, f"✓ Đã liệt kê {len(entries)} video. Bỏ tích video không muốn tải.")
        self._update_selected_count()

    def on_list_failed(self, message):
        _append(self.dl_log, "❌ " + message)
        self._set_listing(False)

    def _set_all_checks(self, checked):
        state = Qt.Checked if checked else Qt.Unchecked
        self.video_list.blockSignals(True)
        for i in range(self.video_list.count()):
            self.video_list.item(i).setCheckState(state)
        self.video_list.blockSignals(False)
        self._update_selected_count()

    def _checked_entries(self):
        out = []
        for i in range(self.video_list.count()):
            it = self.video_list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out

    def _update_selected_count(self, *a):
        n = len(self._checked_entries())
        total = self.video_list.count()
        self.select_label.setText(
            f"Chọn video để tải:  {n}/{total} đã chọn" if total else "Chọn video để tải:")

    def _set_listing(self, listing):
        for x in (self.fetch_btn, self.url_input, self.sort_combo, self.cookie_combo,
                  self.download_btn, self.check_all_btn, self.uncheck_all_btn):
            x.setEnabled(not listing)
        self.fetch_btn.setText("⏳ Đang lấy..." if listing else "🔎  Lấy danh sách")

    def start_download(self):
        entries = self._checked_entries()
        if not entries:
            _append(self.dl_log, "⚠ Hãy 'Lấy danh sách' rồi tích chọn video.")
            return
        self.dl_progress.setValue(0)
        self._set_dl_running(True)
        self.dl_worker = DownloadWorker(
            entries, self.dl_dir,
            cookies_browser=COOKIE_OPTIONS[self.cookie_combo.currentIndex()][1],
            workers=WORKER_OPTIONS[self.dl_workers.currentIndex()][1])
        self.dl_worker.log.connect(lambda m: _append(self.dl_log, m))
        self.dl_worker.progress.connect(
            lambda c, t: (self.dl_progress.setMaximum(max(t, 1)), self.dl_progress.setValue(c)))
        self.dl_worker.finished_signal.connect(self.on_dl_finished)
        self.dl_worker.start()

    def on_dl_finished(self, ok, msg):
        _append(self.dl_log, ("\n✅ " if ok else "\n❌ ") + msg)
        self._set_dl_running(False)
        if ok and self.dl_shutdown.isChecked():
            self._auto_shutdown()

    def _set_dl_running(self, running):
        for x in (self.download_btn, self.url_input, self.sort_combo, self.cookie_combo,
                  self.fetch_btn, self.video_list, self.check_all_btn,
                  self.uncheck_all_btn, self.dl_workers):
            x.setEnabled(not running)
        self.dl_cancel.setEnabled(running)

    # ================================================================= #
    # TAB 2: Dựng video
    # ================================================================= #
    def _build_tab2(self):
        w = QWidget()
        root = QVBoxLayout(w)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)

        inr = QHBoxLayout()
        inr.addWidget(QLabel("Thư mục MP3 + ảnh:"))
        self.in_label = QLineEdit()
        self.in_label.setReadOnly(True)
        self.in_label.setPlaceholderText("thư mục chứa các .mp3 và ảnh (đã chỉnh tay)")
        inr.addWidget(self.in_label, 1)
        b = QPushButton("Chọn...")
        b.clicked.connect(self._choose_in_dir)
        inr.addWidget(b)
        self.check_btn = QPushButton("Kiểm tra ghép cặp")
        self.check_btn.clicked.connect(self.check_pairs)
        inr.addWidget(self.check_btn)
        root.addLayout(inr)

        outr = QHBoxLayout()
        outr.addWidget(QLabel("Lưu video vào:"))
        self.vout_label = QLineEdit(self.out_dir)
        self.vout_label.setReadOnly(True)
        outr.addWidget(self.vout_label, 1)
        b2 = QPushButton("Chọn...")
        b2.clicked.connect(self._choose_out_dir)
        outr.addWidget(b2)
        outr.addWidget(QLabel("Số luồng:"))
        self.build_workers = QComboBox()
        for label, _ in WORKER_OPTIONS:
            self.build_workers.addItem(label)
        self.build_workers.setCurrentIndex(1)
        outr.addWidget(self.build_workers)
        root.addLayout(outr)

        # --- Chèn nhạc ---
        mr = QHBoxLayout()
        mr.addWidget(QLabel("Thư mục nhạc:"))
        self.music_label = QLineEdit()
        self.music_label.setReadOnly(True)
        self.music_label.setPlaceholderText("(tuỳ chọn) thư mục chứa mp3 nhạc nền")
        mr.addWidget(self.music_label, 1)
        b3 = QPushButton("Chọn...")
        b3.clicked.connect(self._choose_music_dir)
        mr.addWidget(b3)
        root.addLayout(mr)

        mr2 = QHBoxLayout()
        mr2.addWidget(QLabel("Số bài chèn:"))
        self.song_combo = QComboBox()
        for label, _ in SONG_OPTIONS:
            self.song_combo.addItem(label)
        mr2.addWidget(self.song_combo)
        mr2.addSpacing(12)
        mr2.addWidget(QLabel("Chèn ngẫu nhiên trong khoảng %:"))
        self.pct_from = QLineEdit("50")
        self.pct_from.setMaximumWidth(60)
        mr2.addWidget(self.pct_from)
        mr2.addWidget(QLabel("→"))
        self.pct_to = QLineEdit("60")
        self.pct_to.setMaximumWidth(60)
        mr2.addWidget(self.pct_to)
        mr2.addStretch(1)
        root.addLayout(mr2)

        # --- Hiệu ứng động ---
        root.addWidget(QLabel("Hiệu ứng động (chọn nhiều):"))
        fxr = QHBoxLayout()
        self.fx_checks = {}
        for key, label in EFFECT_OPTIONS:
            cb = QCheckBox(label)
            self.fx_checks[key] = cb
            fxr.addWidget(cb)
        fxr.addStretch(1)
        root.addLayout(fxr)

        br = QHBoxLayout()
        self.build_btn = QPushButton("🎬  Dựng video")
        self.build_btn.setMinimumHeight(36)
        self.build_btn.clicked.connect(self.start_build)
        br.addWidget(self.build_btn, 2)
        self.build_cancel = QPushButton("Hủy")
        self.build_cancel.setEnabled(False)
        self.build_cancel.clicked.connect(
            lambda: self._cancel(self.build_worker, self.build_cancel))
        br.addWidget(self.build_cancel, 1)
        root.addLayout(br)

        self.build_shutdown = QCheckBox("Tự tắt máy khi dựng xong (chỉ khi thành công)")
        root.addWidget(self.build_shutdown)

        self.build_progress = QProgressBar()
        self.build_progress.setFormat("%v / %m video")
        root.addWidget(self.build_progress)
        root.addWidget(QLabel("Log:"))
        self.build_log = _log_view()
        root.addWidget(self.build_log, 2)
        return w

    def _choose_in_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Chọn thư mục MP3 + ảnh", self.in_dir or os.getcwd())
        if p:
            self.in_dir = p
            self.in_label.setText(p)

    def _choose_out_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu video", self.out_dir)
        if p:
            self.out_dir = p
            self.vout_label.setText(p)

    def _choose_music_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Chọn thư mục nhạc")
        if p:
            self.music_dir = p
            self.music_label.setText(p)

    def check_pairs(self):
        if not (self.in_dir and os.path.isdir(self.in_dir)):
            _append(self.build_log, "⚠ Chọn thư mục MP3 + ảnh trước.")
            return
        pairs, problems = pair_files(self.in_dir)
        self.build_log.clear()
        _append(self.build_log, f"Tìm thấy {len(pairs)} cặp MP3+ảnh khớp tên.")
        if problems:
            _append(self.build_log, f"❌ {len(problems)} file CHƯA ghép cặp:")
            for p in problems[:40]:
                _append(self.build_log, "   • " + p)
        else:
            _append(self.build_log, "✅ Tất cả MP3 và ảnh đều đã map. Sẵn sàng dựng.")

    def _verify_pct(self):
        try:
            a = float(self.pct_from.text().strip())
            b = float(self.pct_to.text().strip())
        except ValueError:
            return None, "Khoảng % chèn nhạc phải là số (vd 50 và 60)."
        if not (0 <= a <= 100 and 0 <= b <= 100):
            return None, "Khoảng % phải nằm trong 0–100."
        if a > b:
            return None, "Giá trị đầu phải ≤ giá trị sau (vd 50 → 60)."
        return (a, b), None

    def start_build(self):
        if not (self.in_dir and os.path.isdir(self.in_dir)):
            _append(self.build_log, "⚠ Chọn thư mục MP3 + ảnh trước.")
            return
        n_songs = SONG_OPTIONS[self.song_combo.currentIndex()][1]
        pct, err = self._verify_pct()
        if n_songs > 0 and err:
            _append(self.build_log, "⚠ " + err)
            return
        if pct is None:
            pct = (50, 60)
        effects = [k for k, _ in EFFECT_OPTIONS if self.fx_checks[k].isChecked()]

        self.build_progress.setValue(0)
        self._set_build_running(True)
        self.build_worker = VideoBuildWorker(
            self.in_dir, self.out_dir, effects=effects,
            music_dir=self.music_dir, n_songs=n_songs,
            pct_from=pct[0], pct_to=pct[1],
            workers=WORKER_OPTIONS[self.build_workers.currentIndex()][1],
            encoder="nvenc")
        self.build_worker.log.connect(lambda m: _append(self.build_log, m))
        self.build_worker.progress.connect(
            lambda c, t: (self.build_progress.setMaximum(max(t, 1)), self.build_progress.setValue(c)))
        self.build_worker.finished_signal.connect(self.on_build_finished)
        self.build_worker.start()

    def on_build_finished(self, ok, msg):
        _append(self.build_log, ("\n✅ " if ok else "\n❌ ") + msg)
        self._set_build_running(False)
        if ok and self.build_shutdown.isChecked():
            self._auto_shutdown()

    def _set_build_running(self, running):
        for x in (self.build_btn, self.check_btn, self.song_combo, self.pct_from,
                  self.pct_to, self.build_workers, *self.fx_checks.values()):
            x.setEnabled(not running)
        self.build_cancel.setEnabled(running)

    # ----------------------------------------------------------------- #
    def _cancel(self, worker, btn):
        if worker and worker.isRunning():
            worker.cancel()
            btn.setEnabled(False)

    def _auto_shutdown(self):
        if ShutdownDialog(self, 60).exec() == QDialog.Accepted:
            import shutdown_util
            err = shutdown_util.poweroff()
            if err:
                QMessageBox.warning(self, "Lỗi tắt máy",
                                    f"Không tắt được máy:\n{err}")
