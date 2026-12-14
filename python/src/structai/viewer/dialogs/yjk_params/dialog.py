"""PySide6 interactive YJK 8.1 complete pre-processing parameter dialog."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.dialogs.yjk_params.constants import _filter_container
from structai.viewer.dialogs.yjk_params.tabs import YjkTabsMixin
from structai.yjk.params import YjkPreprocessParams, load_yjk_params, save_yjk_params


class YjkPreprocessDialog(YjkTabsMixin, QDialog):
    """Complete 8-tab dialog for manually configuring YJK 8.1 pre-processing parameters."""

    def __init__(
        self,
        initial_params: YjkPreprocessParams | dict[str, Any] | str | Path | None = None,
        *,
        on_apply: Callable[[YjkPreprocessParams], None] | None = None,
        default_json_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("YJK 8.1 完整前处理计算参数")
        self.resize(840, 640)
        self._on_apply = on_apply
        self._default_dir = str(default_json_dir or ".")
        initial = (
            YjkPreprocessParams.from_input(initial_params)
            if initial_params is not None
            else YjkPreprocessParams()
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        intro = QLabel(
            "完整覆盖 YJK 8.1 前处理计算参数（总体控制、抗震等级与参数、风荷载与刚度、内力调整、"
            "材料配筋、荷载组合、地下室土水约束及原始 YDB 键值）；修改后点「确定 / 返回」即可生效。"
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("搜索参数（如 阻尼 / 偏心 / 刚性板 / 振型 / 折减）...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_changed)
        root.addWidget(self.search_edit)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(8)

        self.nav_list = QListWidget(self)
        self.nav_list.setFixedWidth(164)
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_row.addWidget(self.nav_list)

        self.tabs = QTabWidget(self)
        self.tabs.tabBar().hide()
        body_row.addWidget(self.tabs, 1)
        root.addLayout(body_row, 1)

        self._build_all_tabs()

        self._tab_titles: list[str] = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        for title in self._tab_titles:
            self.nav_list.addItem(title)
        self.nav_list.setCurrentRow(0)
        self.nav_list.currentRowChanged.connect(self._on_nav_row_changed)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        self.reset_btn = QPushButton("恢复默认", self)
        self.load_btn = QPushButton("导入 JSON...", self)
        self.save_btn = QPushButton("保存 JSON...", self)
        self.ok_btn = QPushButton("确定 / 返回", self)
        self.cancel_btn = QPushButton("取消", self)
        self.ok_btn.setDefault(True)

        self.reset_btn.clicked.connect(self._on_reset)
        self.load_btn.clicked.connect(self._on_load_json)
        self.save_btn.clicked.connect(self._on_save_json)
        self.ok_btn.clicked.connect(self._on_ok)
        self.cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.reset_btn)
        btn_row.addWidget(self.load_btn)
        btn_row.addWidget(self.save_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

        self.apply_params(initial)

    def apply_params(self, params: YjkPreprocessParams | dict[str, Any]) -> None:
        self._apply_tab_params(YjkPreprocessParams.from_input(params))

    def collect_params(self) -> YjkPreprocessParams:
        return YjkPreprocessParams(**self._collect_tab_fields())

    def _on_nav_row_changed(self, row: int) -> None:
        if 0 <= row < self.tabs.count() and self.tabs.currentIndex() != row:
            self.tabs.setCurrentIndex(row)

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < self.nav_list.count() and self.nav_list.currentRow() != index:
            with QSignalBlocker(self.nav_list):
                self.nav_list.setCurrentRow(index)

    def _on_search_changed(self, text: str) -> None:
        query = text.strip()
        counts: list[int] = []
        for idx in range(self.tabs.count()):
            page = self.tabs.widget(idx)
            count = _filter_container(page, query) if page is not None else 0
            counts.append(count)
            item = self.nav_list.item(idx)
            if item is None:
                continue
            base_title = self._tab_titles[idx]
            if not query:
                item.setText(base_title)
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
            elif count > 0:
                item.setText(f"{base_title} ({count})")
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
            else:
                item.setText(base_title)
                item.setForeground(QColor("#64748b"))

        if query:
            cur = self.tabs.currentIndex()
            if not (0 <= cur < len(counts)) or counts[cur] == 0:
                for idx, cnt in enumerate(counts):
                    if cnt > 0:
                        self.tabs.setCurrentIndex(idx)
                        break

    def _on_reset(self) -> None:
        self.apply_params(YjkPreprocessParams())

    def _on_load_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "导入 YJK 前处理参数", self._default_dir, "JSON (*.json);;All Files (*)"
        )
        if not path_str:
            return
        try:
            self.apply_params(load_yjk_params(path_str))
        except Exception as exc:
            QMessageBox.critical(self, "导入参数失败", str(exc))

    def _on_save_json(self) -> None:
        default_file = str(Path(self._default_dir) / "yjk_preprocess_params.json")
        path_str, _ = QFileDialog.getSaveFileName(self, "保存 YJK 前处理参数", default_file, "JSON (*.json)")
        if not path_str:
            return
        try:
            save_yjk_params(self.collect_params(), path_str)
        except Exception as exc:
            QMessageBox.critical(self, "保存参数失败", str(exc))

    def _on_ok(self) -> None:
        params = self.collect_params()
        if self._on_apply is not None:
            self._on_apply(params)
        self.accept()


def launch_yjk_params_dialog(
    initial_params: YjkPreprocessParams | dict[str, Any] | str | Path | None = None,
    *,
    output_json_path: str | Path | None = None,
    headless_test: bool = False,
) -> YjkPreprocessParams | None:
    """Launch ``YjkPreprocessDialog``, returning confirmed parameters or ``None`` if canceled."""
    from PySide6.QtWidgets import QApplication

    prev_qpa = os.environ.get("QT_QPA_PLATFORM")
    if headless_test and not prev_qpa:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    app = QApplication.instance() or QApplication([])
    assert app is not None

    default_dir = Path(output_json_path).parent if output_json_path else None
    dlg = YjkPreprocessDialog(initial_params, default_json_dir=default_dir)
    if headless_test:
        params = dlg.collect_params()
        dlg.close()
        if output_json_path is not None:
            save_yjk_params(params, output_json_path)
        return params

    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    params = dlg.collect_params()
    if output_json_path is not None:
        save_yjk_params(params, output_json_path)
    return params


__all__ = ["YjkPreprocessDialog", "launch_yjk_params_dialog"]
