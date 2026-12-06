from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from video_downloader.core.downloader import DownloadJob
from video_downloader.ui import theme


class DownloadItemWidget(QFrame):
    """Card representing one download in the list."""

    retry_requested = Signal(object)  # emits this widget

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.job: DownloadJob | None = None
        self._final_path: str | None = None
        self._status_color: str = theme.MUTED
        self._status_text: str = "Queued"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(6)

        # --- header row: title + action buttons ---------------------------
        header = QHBoxLayout()
        header.setSpacing(8)

        self.title_label = QLabel("Pending…", self)
        f = self.title_label.font()
        f.setBold(True)
        self.title_label.setFont(f)
        self.title_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.title_label.setWordWrap(True)
        header.addWidget(self.title_label, 1)

        self.copy_btn = QPushButton("Copy URL", self)
        self.copy_btn.setFlat(True)
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.clicked.connect(self._on_copy_url)
        header.addWidget(self.copy_btn)

        self.open_btn = QPushButton("Open file", self)
        self.open_btn.clicked.connect(self._on_open_file)
        self.open_btn.hide()
        header.addWidget(self.open_btn)

        self.folder_btn = QPushButton("Show folder", self)
        self.folder_btn.clicked.connect(self._on_open_folder)
        self.folder_btn.hide()
        header.addWidget(self.folder_btn)

        outer.addLayout(header)

        # --- url ------------------------------------------------------------
        self.url_label = QLabel("", self)
        self.url_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.url_label.setWordWrap(True)
        self._apply_url_style()
        outer.addWidget(self.url_label)

        # --- progress row ----------------------------------------------------
        bar_row = QHBoxLayout()
        bar_row.setSpacing(10)

        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        bar_row.addWidget(self.bar, 1)

        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setFixedWidth(90)
        self.cancel_btn.clicked.connect(self._on_cancel)
        bar_row.addWidget(self.cancel_btn)

        self.retry_btn = QPushButton("Retry", self)
        self.retry_btn.setFixedWidth(90)
        self.retry_btn.clicked.connect(lambda: self.retry_requested.emit(self))
        self.retry_btn.hide()
        bar_row.addWidget(self.retry_btn)

        outer.addLayout(bar_row)

        # --- status row ------------------------------------------------------
        self.status_label = QLabel("Queued", self)
        self._apply_muted_style()
        outer.addWidget(self.status_label)

    # ------------------------------------------------------------- job attach --

    def attach(self, job: DownloadJob) -> None:
        """Bind a (re)created job to this card and reset the UI."""
        self.job = job
        self._final_path = None

        self.title_label.setText("Resolving…")
        self.url_label.setText(job.url)
        self.bar.setObjectName("")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.setStatus(DownloadJob.STATE_QUEUED, "Queued")
        self.cancel_btn.show()
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Cancel")
        self.retry_btn.hide()
        self.open_btn.hide()
        self.folder_btn.hide()

        job.state_changed.connect(self._on_state_changed)
        job.progress.connect(self._on_progress)
        job.title_resolved.connect(self._on_title_resolved)
        job.finished.connect(self._on_finished)
        job.failed.connect(self._on_failed)

    # ----------------------------------------------------------------- status --

    def setStatus(self, state: str, text: str, color: str | None = None) -> None:
        self._status_color = color or theme.MUTED
        self._status_text = text
        self.status_label.setText(f"●  {text}")
        self.status_label.setStyleSheet(
            f"color: {self._status_color}; font-weight: 600;"
        )

    def _on_title_resolved(self, title: str) -> None:
        self.title_label.setText(title)

    def _on_progress(self, pct: float, speed: str, eta: str) -> None:
        if pct < 0:
            self.bar.setRange(0, 0)
            return
        self.bar.setRange(0, 100)
        self.bar.setValue(int(pct))
        parts = [f"{pct:.1f}%"]
        if speed:
            parts.append(speed)
        if eta:
            parts.append(f"ETA {eta}")
        self.status_label.setText("   •   ".join(parts))
        self._apply_muted_style()

    def _on_state_changed(self, state: str, message: str) -> None:
        if state == DownloadJob.STATE_DOWNLOADING:
            self.setStatus(state, "Downloading…", theme.ACCENT)
            self.bar.setRange(0, 0)
        elif state in (DownloadJob.STATE_CONVERTING, DownloadJob.STATE_REMUXING):
            self.setStatus(state, message or "Processing…", theme.WARNING)
            self.bar.setRange(0, 0)

    def _on_finished(self, path: str) -> None:
        self._final_path = path
        self.bar.setObjectName("successBar")
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.setStatus(DownloadJob.STATE_COMPLETED, "Completed", theme.SUCCESS)
        self.cancel_btn.hide()
        self.retry_btn.hide()
        self.open_btn.show()
        self.folder_btn.show()

    def _on_failed(self, message: str) -> None:
        self.bar.setObjectName("errorBar")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.setStatus(DownloadJob.STATE_FAILED, "Failed", theme.DANGER)
        self.cancel_btn.hide()
        self.retry_btn.show()
        self._set_tooltip(message)

    # --------------------------------------------------------------- actions --

    def _on_cancel(self) -> None:
        if self.job is not None:
            self.job.cancel()
        self.cancel_btn.setEnabled(False)
        self.setStatus(DownloadJob.STATE_CANCELLED, "Cancelled")

    def _on_copy_url(self) -> None:
        if self.job is not None:
            from PySide6.QtWidgets import QApplication

            QApplication.clipboard().setText(self.job.url)

    def _on_open_file(self) -> None:
        if self._final_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._final_path))

    def _on_open_folder(self) -> None:
        if self._final_path:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(self._final_path).parent))
            )

    # --------------------------------------------------------------- styling --

    def _apply_url_style(self) -> None:
        self.url_label.setStyleSheet(f"color: {theme.MUTED};")

    def _apply_muted_style(self) -> None:
        self._status_color = theme.MUTED
        self.status_label.setStyleSheet(f"color: {theme.MUTED};")

    def _set_tooltip(self, message: str) -> None:
        self.status_label.setToolTip(message)

    def refresh_theme(self) -> None:
        """Re-apply theme-dependent inline colors (called on theme toggle).

        Progress-bar tinting is handled by the app-wide QSS, which Qt
        re-polishes automatically when the stylesheet is re-applied.
        """
        self._apply_url_style()
        if self.status_label.text().startswith("●"):
            self.status_label.setStyleSheet(
                f"color: {self._status_color}; font-weight: 600;"
            )
