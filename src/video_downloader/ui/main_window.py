from __future__ import annotations

import logging
import re
from collections import deque

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from video_downloader.config import Config
from video_downloader.config import load as load_config
from video_downloader.config import save as save_config
from video_downloader.core.binary_manager import BinaryError, BinaryManager
from video_downloader.core.downloader import DownloadJob
from video_downloader.core.hardware import CPU_FALLBACK
from video_downloader.core.hardware import detect as detect_hardware
from video_downloader.ui import theme
from video_downloader.ui.download_item import DownloadItemWidget
from video_downloader.ui.settings_dialog import SettingsDialog
from video_downloader.ui.theme import apply_theme

log = logging.getLogger(__name__)

VIDEO_QUALITIES = ["best", "2160p", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"]
AUDIO_QUALITIES = ["best", "320k", "256k", "192k", "128k"]


# --------------------------------------------------------------------------- #
# Setup worker (binary provisioning)
# --------------------------------------------------------------------------- #

class _SetupWorker(QObject):
    progress = Signal(str, float)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: BinaryManager):
        super().__init__()
        self.manager = manager

    def run(self) -> None:
        try:
            result = self.manager.ensure_all(progress_cb=self._on_progress)
        except BinaryError as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"Unexpected error while preparing components: {exc}")
            return
        # Optional: make sure a Deno JS runtime is available for yt-dlp's
        # YouTube challenge solver. Never fatal — without it downloads still
        # work, just with reduced format availability.
        self._on_progress("Checking JavaScript runtime for YouTube…", -1.0)
        deno_path = None
        try:
            deno_path = self.manager.ensure_js_runtime(progress_cb=self._on_progress)
        except Exception as exc:  # noqa: BLE001
            log.warning("JS runtime check failed: %s", exc)
        result["js_runtime_dir"] = (
            deno_path.parent if deno_path is not None
            and "managed" in self.manager.sources.get("deno", "")
            else None
        )
        self.finished.emit(result)

    def _on_progress(self, message: str, fraction: float | None) -> None:
        self.progress.emit(message, -1.0 if fraction is None else fraction)


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Downloader")
        self.resize(980, 760)
        self.cfg: Config = load_config()

        self._yt_dlp = None
        self._ffmpeg = None
        self._js_runtime_dir = None
        self._hardware = CPU_FALLBACK
        self._binary_manager: BinaryManager | None = None
        self._setup_thread: QThread | None = None
        self._setup_worker: _SetupWorker | None = None

        self._active_jobs: list[DownloadJob] = []
        self._pending: deque[DownloadItemWidget] = deque()

        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.stack.addWidget(self._build_setup_view())
        self.stack.addWidget(self._build_main_view())

        self._build_toolbar()
        self._install_shortcuts()

        # Collapse "system" to a concrete light/dark choice up front: the UI
        # only offers a two-state toggle from here on.
        self.cfg.theme = theme.resolve_mode(self.cfg.theme)
        apply_theme(QApplication.instance(), self.cfg.theme)
        self._start_setup()

    # ------------------------------------------------------------- toolbar --

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main", self)
        tb.setMovable(False)
        tb.setFloatable(False)
        self.addToolBar(tb)

        self.theme_action = QAction("", self)
        self.theme_action.setToolTip("Switch between light and dark theme")
        self.theme_action.triggered.connect(self._toggle_theme)
        tb.addAction(self.theme_action)
        self._update_theme_action()

        tb.addSeparator()

        self.settings_action = QAction("⚙  Settings", self)
        self.settings_action.triggered.connect(self._open_settings)
        tb.addAction(self.settings_action)

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+V"), self, activated=self._paste_urls,
                  context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._on_add_downloads)

    # ------------------------------------------------------------ setup UI --

    def _build_setup_view(self) -> QWidget:
        w = QWidget(self)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addStretch(1)

        icon = self.windowIcon()
        if not icon.isNull():
            icon_label = QLabel(w)
            icon_label.setPixmap(icon.pixmap(72, 72))
            icon_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(icon_label)

        title = QLabel("Video Downloader", w)
        f = title.font()
        f.setPointSize(f.pointSize() + 8)
        f.setBold(True)
        title.setFont(f)
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        self.setup_status = QLabel("Preparing video engine…", w)
        self.setup_status.setAlignment(Qt.AlignCenter)
        self.setup_status.setStyleSheet(f"color: {theme.MUTED};")
        layout.addWidget(self.setup_status)

        self.setup_bar = QProgressBar(w)
        self.setup_bar.setRange(0, 0)
        self.setup_bar.setTextVisible(False)
        self.setup_bar.setMaximumWidth(420)
        layout.addWidget(self.setup_bar, alignment=Qt.AlignCenter)

        self.setup_retry = QPushButton("Retry", w)
        self.setup_retry.setEnabled(False)
        self.setup_retry.clicked.connect(self._start_setup)
        layout.addWidget(self.setup_retry, alignment=Qt.AlignCenter)

        layout.addStretch(1)
        return w

    def _start_setup(self) -> None:
        self.setup_retry.setEnabled(False)
        self.setup_status.setText("Preparing video engine…")
        self.setup_bar.setRange(0, 0)

        manager = BinaryManager(prefer_system=self.cfg.use_system_binaries)
        self._binary_manager = manager
        thread = QThread(self)
        worker = _SetupWorker(manager)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.progress.connect(self._on_setup_progress)
        worker.finished.connect(self._on_setup_finished)
        worker.failed.connect(self._on_setup_failed)

        self._setup_thread = thread
        self._setup_worker = worker
        thread.start()

    def _on_setup_progress(self, message: str, fraction: float) -> None:
        self.setup_status.setText(message)
        if fraction < 0:
            self.setup_bar.setRange(0, 0)
        else:
            self.setup_bar.setRange(0, 100)
            self.setup_bar.setValue(int(fraction * 100))

    def _on_setup_finished(self, paths: dict) -> None:
        self._yt_dlp = paths.get("yt-dlp")
        self._ffmpeg = paths.get("ffmpeg")
        self._js_runtime_dir = paths.get("js_runtime_dir")
        if self._yt_dlp is None or self._ffmpeg is None:
            self._on_setup_failed("Binary setup did not produce yt-dlp and ffmpeg paths.")
            return

        # Detect hardware encoders once, now that ffmpeg is available.
        self.setup_status.setText("Detecting hardware acceleration…")
        self.setup_bar.setRange(0, 0)
        QApplication.processEvents()
        try:
            self._hardware = detect_hardware(self._ffmpeg, use_hardware=self.cfg.use_hardware)
        except Exception as exc:  # noqa: BLE001
            self._hardware = CPU_FALLBACK
            log.warning("Hardware detection failed: %s", exc)

        self.setup_bar.setRange(0, 100)
        self.setup_bar.setValue(100)
        self._refresh_encoding_label()
        self._report_binary_sources()
        self.stack.setCurrentIndex(1)
        self._teardown_setup_thread()

    def _report_binary_sources(self) -> None:
        """Surface where each binary came from (system vs app-managed)."""
        manager = self._binary_manager
        if manager is None or not manager.sources:
            return
        parts = [f"{name}: {info}" for name, info in manager.sources.items()]
        self.statusBar().showMessage("  •  ".join(parts), 15000)
        log.info("Binary sources: %s", manager.sources)

    def _on_setup_failed(self, message: str) -> None:
        self.setup_bar.setRange(0, 100)
        self.setup_bar.setValue(0)
        self.setup_status.setText(f"Setup failed: {message}")
        self.setup_retry.setEnabled(True)
        self._teardown_setup_thread()

    def _teardown_setup_thread(self) -> None:
        if self._setup_thread is not None:
            self._setup_thread.quit()
            self._setup_thread.wait(2000)
            self._setup_thread = None
            self._setup_worker = None

    # ------------------------------------------------------------- main UI --

    def _build_main_view(self) -> QWidget:
        w = QWidget(self)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        # ---- input card ----------------------------------------------------
        input_card = QFrame(w)
        input_card.setObjectName("card")
        ic_layout = QVBoxLayout(input_card)
        ic_layout.setContentsMargins(16, 14, 16, 14)
        ic_layout.setSpacing(8)

        heading = QLabel("Add videos", input_card)
        hf = heading.font()
        hf.setPointSize(hf.pointSize() + 2)
        hf.setBold(True)
        heading.setFont(hf)
        ic_layout.addWidget(heading)

        self._hint_label = QLabel(
            "One URL per line — or drag & drop links here. "
            "Single videos and playlists are both supported.",
            input_card,
        )
        self._hint_label.setStyleSheet(f"color: {theme.MUTED};")
        ic_layout.addWidget(self._hint_label)

        self.url_input = QPlainTextEdit(input_card)
        self.url_input.setPlaceholderText(
            "https://www.youtube.com/watch?v=...\n"
            "https://www.youtube.com/playlist?list=..."
        )
        self.url_input.setFixedHeight(96)
        self.url_input.setAcceptDrops(True)
        ic_layout.addWidget(self.url_input)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        paste_btn = QPushButton("Paste", input_card)
        paste_btn.clicked.connect(self._paste_urls)
        btn_row.addWidget(paste_btn)

        clear_btn = QPushButton("Clear", input_card)
        clear_btn.clicked.connect(lambda: self.url_input.clear())
        btn_row.addWidget(clear_btn)

        btn_row.addStretch(1)

        self.add_btn = QPushButton("⬇  Add Downloads", input_card)
        self.add_btn.setObjectName("primaryButton")
        self.add_btn.setDefault(True)
        self.add_btn.setToolTip("Ctrl+Enter")
        self.add_btn.clicked.connect(self._on_add_downloads)
        btn_row.addWidget(self.add_btn)
        ic_layout.addLayout(btn_row)

        layout.addWidget(input_card)

        # ---- options card (front-and-center: quality, audio-only, folder) --
        opts_card = QFrame(w)
        opts_card.setObjectName("card")
        oc = QVBoxLayout(opts_card)
        oc.setContentsMargins(16, 12, 16, 12)
        oc.setSpacing(10)

        quality_row = QHBoxLayout()
        quality_row.setSpacing(8)

        quality_row.addWidget(QLabel("Video quality:", opts_card))
        self.video_quality = QComboBox(opts_card)
        for q in VIDEO_QUALITIES:
            self.video_quality.addItem("Best available" if q == "best" else q, q)
        self._select_combo(self.video_quality, self.cfg.default_video_quality)
        self.video_quality.currentIndexChanged.connect(self._on_quality_changed)
        quality_row.addWidget(self.video_quality)

        quality_row.addSpacing(12)
        quality_row.addWidget(QLabel("Audio quality:", opts_card))
        self.audio_quality = QComboBox(opts_card)
        for q in AUDIO_QUALITIES:
            self.audio_quality.addItem("Best available" if q == "best" else q, q)
        self._select_combo(self.audio_quality, self.cfg.default_audio_quality)
        self.audio_quality.currentIndexChanged.connect(self._on_quality_changed)
        quality_row.addWidget(self.audio_quality)

        quality_row.addSpacing(12)
        self.audio_only = QCheckBox("Audio only", opts_card)
        self.audio_only.setToolTip(
            "Extract just the audio track (converted to M4A). "
            "Video quality is ignored while this is on."
        )
        self.audio_only.setChecked(self.cfg.audio_only)
        self.audio_only.toggled.connect(self._on_audio_only_toggled)
        quality_row.addWidget(self.audio_only)

        quality_row.addStretch(1)
        oc.addLayout(quality_row)
        self.video_quality.setEnabled(not self.cfg.audio_only)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        folder_row.addWidget(QLabel("Save to:", opts_card))
        self.output_dir = QLineEdit(str(self.cfg.resolved_download_dir()), opts_card)
        self.output_dir.setPlaceholderText("System Downloads folder")
        self.output_dir.setToolTip(
            "Where finished files are written. Defaults to your Downloads folder."
        )
        self.output_dir.editingFinished.connect(self._on_output_dir_changed)
        folder_row.addWidget(self.output_dir, 1)
        browse_btn = QPushButton("Browse…", opts_card)
        browse_btn.clicked.connect(self._on_browse_output)
        folder_row.addWidget(browse_btn)
        oc.addLayout(folder_row)

        layout.addWidget(opts_card)

        # ---- list header ---------------------------------------------------
        header_row = QHBoxLayout()
        downloads_label = QLabel("Downloads", w)
        df = downloads_label.font()
        df.setBold(True)
        downloads_label.setFont(df)
        header_row.addWidget(downloads_label)
        header_row.addStretch(1)
        self.count_label = QLabel("", w)
        self.count_label.setStyleSheet(f"color: {theme.MUTED};")
        header_row.addWidget(self.count_label)
        layout.addLayout(header_row)

        # ---- download list -------------------------------------------------
        self.scroll = QScrollArea(w)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.list_container = QWidget(self.scroll)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(2, 2, 2, 2)
        self.list_layout.setSpacing(10)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_container)
        layout.addWidget(self.scroll, 1)

        # ---- status bar ----------------------------------------------------
        self.encoding_label = QLabel("", self)
        self.statusBar().addWidget(self.encoding_label)
        self.statusBar().showMessage("Ready")

        return w

    def _refresh_encoding_label(self) -> None:
        self.encoding_label.setText(f"Encoder: {self._hardware.label}")

    @staticmethod
    def _select_combo(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _on_quality_changed(self, _index: int = 0) -> None:
        self.cfg.default_video_quality = self.video_quality.currentData()
        self.cfg.default_audio_quality = self.audio_quality.currentData()
        save_config(self.cfg)

    def _on_audio_only_toggled(self, checked: bool) -> None:
        self.cfg.audio_only = checked
        self.video_quality.setEnabled(not checked)
        save_config(self.cfg)

    def _on_output_dir_changed(self) -> None:
        text = self.output_dir.text().strip()
        if text and text != self.cfg.download_dir:
            self.cfg.download_dir = text
            save_config(self.cfg)

    def _on_browse_output(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Select download folder", self.output_dir.text()
        )
        if path:
            self.output_dir.setText(path)
            self.cfg.download_dir = path
            save_config(self.cfg)

    # -------------------------------------------------------------- events --

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        event.accept()

    def dropEvent(self, event) -> None:
        text_parts: list[str] = []
        for url in event.mimeData().urls():
            u = url.toString()
            if u.lower().startswith(("http://", "https://")):
                text_parts.append(u)
        if not text_parts and event.mimeData().hasText():
            text_parts.append(event.mimeData().text())
        if text_parts:
            existing = self.url_input.toPlainText().strip()
            joined = "\n".join([existing] + text_parts) if existing else "\n".join(text_parts)
            self.url_input.setPlainText(joined)
            self.statusBar().showMessage("Links added to the input box.", 3000)
        event.acceptProposedAction()

    # ---------------------------------------------------------- interaction --

    def _toggle_theme(self) -> None:
        # Two states only: light ↔ dark. "system" is resolved once at startup.
        self.cfg.theme = "light" if self.cfg.theme == "dark" else "dark"
        apply_theme(QApplication.instance(), self.cfg.theme)
        save_config(self.cfg)
        self._update_theme_action()
        # Inline colors baked into labels don't follow the QSS; re-apply them.
        for label in (getattr(self, "_hint_label", None), self.count_label,
                      getattr(self, "setup_status", None)):
            if label is not None:
                label.setStyleSheet(f"color: {theme.MUTED};")
        for item in self.findChildren(DownloadItemWidget):
            item.refresh_theme()

    def _update_theme_action(self) -> None:
        """Label the theme button with what clicking it will switch TO."""
        target = "Light" if self.cfg.theme == "dark" else "Dark"
        self.theme_action.setText(f"◐  {target}")
        self.theme_action.setToolTip(f"Switch to the {target.lower()} theme")

    def _paste_urls(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            existing = self.url_input.toPlainText().strip()
            self.url_input.setPlainText(f"{existing}\n{text}" if existing else text)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        prev = self.cfg
        self.cfg = dlg.result_config()
        save_config(self.cfg)
        self._refresh_encoding_label()

        # Binary source preference changed → re-run provisioning so a system
        # binary is picked up (or the managed ones are re-resolved).
        if prev.use_system_binaries != self.cfg.use_system_binaries:
            self.stack.setCurrentIndex(0)
            self._start_setup()
            return

        # Re-probe hardware if the preference changed and ffmpeg is ready.
        if prev.use_hardware != self.cfg.use_hardware and self._ffmpeg is not None:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._hardware = detect_hardware(self._ffmpeg, use_hardware=self.cfg.use_hardware)
            except Exception:  # noqa: BLE001
                pass
            finally:
                QApplication.restoreOverrideCursor()
            self._refresh_encoding_label()

        self.statusBar().showMessage("Settings saved.", 3000)

    # ------------------------------------------------------------ downloads --

    def _on_add_downloads(self) -> None:
        if self._yt_dlp is None or self._ffmpeg is None:
            QMessageBox.warning(self, "Not ready", "The video engine is still preparing.")
            return

        urls = self._parse_urls(self.url_input.toPlainText())
        if not urls:
            self.statusBar().showMessage("Enter at least one valid URL.", 4000)
            self.url_input.setFocus()
            return

        save_config(self.cfg)

        added = 0
        for url in urls:
            item = DownloadItemWidget(self.list_container)
            item.retry_requested.connect(self._on_retry)
            self.list_layout.insertWidget(self.list_layout.count() - 1, item)
            self._queue_item(item, url)
            added += 1

        self.url_input.clear()
        self.statusBar().showMessage(f"Added {added} download{'s' if added != 1 else ''}.", 3000)
        self._update_count_label()

    def _queue_item(self, item: DownloadItemWidget, url: str) -> None:
        job = DownloadJob(
            url,
            yt_dlp=self._yt_dlp,
            ffmpeg=self._ffmpeg,
            output_dir=self.cfg.resolved_download_dir(),
            video_quality=self.cfg.default_video_quality,
            audio_quality=self.cfg.default_audio_quality,
            audio_only=self.cfg.audio_only,
            cookies_file=self.cfg.cookies_file,
            browser_cookies=self.cfg.browser_cookies,
            hardware=self._hardware,
            include_playlists=self.cfg.include_playlists,
            concurrent_fragments=self.cfg.concurrent_fragments,
            sponsorblock=self.cfg.sponsorblock,
            subtitles=self.cfg.download_subtitles,
            subtitle_langs=self.cfg.subtitle_langs,
            embed_metadata=self.cfg.embed_metadata,
            embed_thumbnail=self.cfg.embed_thumbnail,
            js_runtime_dir=self._js_runtime_dir,
            parent=self,
        )
        job.finished.connect(lambda _path, it=item: self._on_job_done(it))
        job.failed.connect(lambda _msg, it=item: self._on_job_done(it))
        item.attach(job)

        limit = max(1, self.cfg.concurrent_downloads)
        if len(self._active_jobs) < limit:
            self._start_job(item, job)
        else:
            self._pending.append(item)

    def _start_job(self, item: DownloadItemWidget, job: DownloadJob) -> None:
        self._active_jobs.append(job)
        job.start()

    def _on_job_done(self, item: DownloadItemWidget) -> None:
        if item.job in self._active_jobs:
            self._active_jobs.remove(item.job)
        self._update_count_label()
        self._pump_queue()

    def _pump_queue(self) -> None:
        limit = max(1, self.cfg.concurrent_downloads)
        while self._pending and len(self._active_jobs) < limit:
            item = self._pending.popleft()
            if item.job is not None:
                self._start_job(item, item.job)
        self._update_count_label()

    def _on_retry(self, item: DownloadItemWidget) -> None:
        if self._yt_dlp is None or self._ffmpeg is None or item.job is None:
            return
        url = item.job.url
        self._queue_item(item, url)
        self._update_count_label()

    def _update_count_label(self) -> None:
        queued = len(self._pending)
        active = len(self._active_jobs)
        parts = []
        if active:
            parts.append(f"{active} active")
        if queued:
            parts.append(f"{queued} queued")
        self.count_label.setText(" • ".join(parts))

    # --------------------------------------------------------------- parse --

    @staticmethod
    def _parse_urls(text: str) -> list[str]:
        parts = re.split(r"[\s,]+", text)
        seen = set()
        out = []
        for p in parts:
            p = p.strip()
            if not p or p in seen:
                continue
            if not p.lower().startswith(("http://", "https://")):
                continue
            seen.add(p)
            out.append(p)
        return out
