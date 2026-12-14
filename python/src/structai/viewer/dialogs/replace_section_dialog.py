"""Modal dialog for replacing frame member or slab/wall sections."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.widgets.model_tree_panel import _ROLE_ZH


class ReplaceSectionDialog(QDialog):
    """Modal dialog for replacing frame member or slab/wall sections from the model tree."""

    def __init__(
        self,
        *,
        entity_kind: str,
        role: str,
        current_section: str,
        group_count: int,
        global_count: int,
        available_sections: list[str],
        default_global: bool = False,
        on_add_section: Callable[[], str | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._entity_kind = entity_kind
        self._on_add_section = on_add_section
        self.setWindowTitle("替换截面 / Replace Section")
        self.setMinimumWidth(380)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)
        role_label = _ROLE_ZH.get(role, role)
        info_text = f"{role_label} · `{current_section or '未指定'}`（当前分组 {group_count} 个）"
        self.info_label = QLabel(info_text, self)
        self.info_label.setWordWrap(True)
        form.addRow("目标分组:", self.info_label)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(6)
        self.section_combo = QComboBox(self)
        self.section_combo.setEditable(True)
        seen: set[str] = set()
        candidates = list(available_sections)
        if entity_kind == "area":
            presets = (
                ["WALL_200", "WALL_250", "WALL_300", "WALL_350", "WALL_400"]
                if role == "wall"
                else ["SLAB_100", "SLAB_120", "SLAB_150", "SLAB_180", "SLAB_200", "SLAB_250"]
            )
            candidates.extend(presets)
        for sec in candidates:
            clean = str(sec).strip()
            if clean and clean not in seen:
                seen.add(clean)
                self.section_combo.addItem(clean)
        if current_section:
            if current_section not in seen:
                self.section_combo.insertItem(0, current_section)
            self.section_combo.setCurrentText(current_section)
        sec_row.addWidget(self.section_combo, 1)

        if entity_kind == "member" and on_add_section is not None:
            self.add_sec_btn = QPushButton("+ 新建", self)
            self.add_sec_btn.setToolTip("打开自定义截面添加对话框")
            self.add_sec_btn.clicked.connect(self._on_add_clicked)
            sec_row.addWidget(self.add_sec_btn)

        form.addRow("目标截面:", sec_row)

        hint_text = (
            "可选择或直接输入板/墙截面（如 SLAB_150、WALL_250 或简写 150mm）"
            if entity_kind == "area"
            else "可选择模型已有截面，或输入国标规格/简写（如 HN800、BM450x1000、BOX600x600x25）"
        )
        hint_label = QLabel(hint_text, self)
        hint_label.setWordWrap(True)
        hint_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        form.addRow("", hint_label)

        self.global_check = QCheckBox(
            f"同时替换全模型所有 `{current_section}` 构件 (共 {global_count} 个)",
            self,
        )
        show_global = bool(current_section) and global_count > group_count
        self.global_check.setVisible(show_global)
        self.global_check.setChecked(bool(default_global and show_global))
        form.addRow("", self.global_check)

        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_add_clicked(self) -> None:
        if self._on_add_section is None:
            return
        created_id = self._on_add_section()
        if created_id:
            if self.section_combo.findText(created_id) < 0:
                self.section_combo.insertItem(0, created_id)
            self.section_combo.setCurrentText(created_id)

    def selected_section(self) -> str:
        return self.section_combo.currentText().strip()

    def apply_globally(self) -> bool:
        return bool(self.global_check.isVisible() and self.global_check.isChecked())


__all__ = ["ReplaceSectionDialog"]
