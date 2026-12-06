from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from video_downloader.config import BROWSER_COOKIES, Config


class SettingsDialog(QDialog):
    """Modal settings editor. Read `result_config()` after accept()."""

    def __init__(self, cfg: Config, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(480)
        self._cfg = cfg

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        layout.addWidget(self._build_downloads_group())
        layout.addWidget(self._build_postprocessing_group())
        layout.addWidget(self._build_signin_group())

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # -------------------------------------------------------------- groups --

    def _build_downloads_group(self) -> QGroupBox:
        box = QGroupBox("Downloads", self)
        form = QFormLayout(box)
        form.setSpacing(8)

        note = QLabel(
            "Quality, audio-only and the output folder are set on the main "
            "screen. This dialog covers behaviour settings.",
            box,
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        form.addRow(note)

        self.concurrent = QSpinBox(box)
        self.concurrent.setRange(1, 6)
        self.concurrent.setValue(max(1, self._cfg.concurrent_downloads))
        self.concurrent.setSuffix("  downloads at once")
        form.addRow("Concurrency:", self.concurrent)

        self.fragments = QSpinBox(box)
        self.fragments.setRange(1, 16)
        self.fragments.setValue(max(1, self._cfg.concurrent_fragments))
        self.fragments.setSuffix("  parallel connections")
        self.fragments.setToolTip(
            "yt-dlp --concurrent-fragments: splits each download into parallel "
            "connections. Higher values use more bandwidth for a single file."
        )
        form.addRow("Speed:", self.fragments)

        self.include_playlists = QCheckBox("Expand playlist URLs into all their videos", box)
        self.include_playlists.setChecked(self._cfg.include_playlists)
        form.addRow("", self.include_playlists)

        self.use_system_binaries = QCheckBox(
            "Use yt-dlp / ffmpeg already installed on this system",
            box,
        )
        self.use_system_binaries.setToolTip(
            "Detects verified copies from PATH and package managers (winget, "
            "scoop, Chocolatey, Homebrew, pip, snap…). When enabled, the app "
            "skips downloading its own copies. Disable to always use the "
            "app-managed binaries."
        )
        self.use_system_binaries.setChecked(self._cfg.use_system_binaries)
        form.addRow("", self.use_system_binaries)

        self.use_hardware = QCheckBox("Use hardware encoder for conversions (GPU)", box)
        self.use_hardware.setChecked(self._cfg.use_hardware)
        form.addRow("", self.use_hardware)

        return box

    def _build_postprocessing_group(self) -> QGroupBox:
        box = QGroupBox("Enrichment & post-processing", self)
        form = QFormLayout(box)
        form.setSpacing(8)

        self.embed_metadata = QCheckBox("Embed title, artist and description metadata", box)
        self.embed_metadata.setChecked(self._cfg.embed_metadata)
        form.addRow("", self.embed_metadata)

        self.embed_thumbnail = QCheckBox("Embed video thumbnail as cover art", box)
        self.embed_thumbnail.setChecked(self._cfg.embed_thumbnail)
        form.addRow("", self.embed_thumbnail)

        self.subtitles = QCheckBox("Download and embed subtitles", box)
        self.subtitles.setChecked(self._cfg.download_subtitles)
        form.addRow("", self.subtitles)

        lang_row = QWidget(box)
        row = QHBoxLayout(lang_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.subtitle_langs = QLineEdit(self._cfg.subtitle_langs, lang_row)
        self.subtitle_langs.setPlaceholderText("e.g.  en  or  en,de,fr  or  en.*")
        row.addWidget(self.subtitle_langs, 1)
        form.addRow("Subtitle languages:", lang_row)

        self.sponsorblock = QCheckBox(
            "Remove sponsored segments (via SponsorBlock)", box
        )
        self.sponsorblock.setToolTip(
            "Uses yt-dlp's SponsorBlock integration to cut out sponsorship, "
            "self-promotion and filler segments."
        )
        self.sponsorblock.setChecked(self._cfg.sponsorblock)
        form.addRow("", self.sponsorblock)

        return box

    def _build_signin_group(self) -> QGroupBox:
        box = QGroupBox("Sign-in / cookies", self)
        form = QFormLayout(box)
        form.setSpacing(8)

        note = QLabel(
            "Useful for age-restricted or region-locked content. The browser "
            "must be closed for cookie extraction to work reliably.",
            box,
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        form.addRow(note)

        self.browser = QComboBox(box)
        labels = {
            "": "None",
            "firefox": "Firefox",
            "chrome": "Chrome",
            "chromium": "Chromium",
            "edge": "Edge",
            "brave": "Brave",
            "opera": "Opera",
            "vivaldi": "Vivaldi",
            "safari": "Safari (macOS)",
        }
        for key in BROWSER_COOKIES:
            self.browser.addItem(labels.get(key, key), key)
        self._select(self.browser, self._cfg.browser_cookies)
        form.addRow("Browser cookies:", self.browser)

        cookie_row = QWidget(box)
        row = QHBoxLayout(cookie_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.cookies_file = QLineEdit(self._cfg.cookies_file, cookie_row)
        self.cookies_file.setPlaceholderText("cookies.txt (takes priority)")
        self.cookies_file.setReadOnly(True)
        import_btn = QPushButton("Import…", cookie_row)
        import_btn.clicked.connect(self._import_cookies)
        clear_btn = QPushButton("Clear", cookie_row)
        clear_btn.clicked.connect(self._clear_cookies)
        row.addWidget(self.cookies_file, 1)
        row.addWidget(import_btn)
        row.addWidget(clear_btn)
        form.addRow("cookies.txt:", cookie_row)

        return box

    # ------------------------------------------------------------ actions --

    def _import_cookies(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select cookies.txt", "", "Cookies files (*.txt);;All files (*)"
        )
        if path:
            self.cookies_file.setText(path)

    def _clear_cookies(self) -> None:
        self.cookies_file.clear()

    @staticmethod
    def _select(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # -------------------------------------------------------------- result --

    def result_config(self) -> Config:
        cfg = self._cfg
        cfg.concurrent_downloads = self.concurrent.value()
        cfg.concurrent_fragments = self.fragments.value()
        cfg.include_playlists = self.include_playlists.isChecked()
        cfg.use_system_binaries = self.use_system_binaries.isChecked()
        cfg.use_hardware = self.use_hardware.isChecked()
        cfg.embed_metadata = self.embed_metadata.isChecked()
        cfg.embed_thumbnail = self.embed_thumbnail.isChecked()
        cfg.download_subtitles = self.subtitles.isChecked()
        cfg.subtitle_langs = self.subtitle_langs.text().strip() or "en"
        cfg.sponsorblock = self.sponsorblock.isChecked()
        cfg.browser_cookies = self.browser.currentData() or ""
        cfg.cookies_file = self.cookies_file.text()
        return cfg
