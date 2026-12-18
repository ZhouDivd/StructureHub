"""Unit tests for viewer lifecycle, undo/dirty tracking, drag-and-drop, and alignment ergonomics."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from structai.usm import (
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    save_usm,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.editor import ModelEditSession, _copy_model_for_undo, _ModelSwapEdit
from structai.viewer.multi_viewport import MultiViewportGrid, _SubViewportPane
from structai.viewer.themes import get_theme_tokens
from structai.viewer.workbench import ManualOpsPanel


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model(*, with_results: bool = False) -> UsmModel:
    n1_xyz = (0.0, 0.0, 0.0)
    n2_xyz = (0.0, 0.0, 3.6)
    n3_xyz = (6.0, 0.0, 3.6)
    return UsmModel(
        meta=Meta(project="ErgonomicsTest"),
        materials=[
            Material(
                id="Q355",
                type="steel",
                grade="Q355",
                e=2.06e8,
                nu=0.3,
                density=78.5,
                fy=3.55e5,
            )
        ],
        sections=[
            Section(
                id="H400x200",
                shape="rect",
                dims={"b": 0.2, "h": 0.4},
                material_id="Q355",
            )
        ],
        nodes=[
            Node(id="N1", xyz=n1_xyz, restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=n2_xyz),
            Node(id="N3", xyz=n3_xyz),
        ],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="H400x200",
                role="column",
                local_axes=compute_csi_axes(n1_xyz, n2_xyz),
            ),
            Member(
                id="B1",
                i_node="N2",
                j_node="N3",
                section_id="H400x200",
                role="beam",
                local_axes=compute_csi_axes(n2_xyz, n3_xyz),
            ),
        ],
        results=UsmResults() if with_results else None,
    )


# ----------------------------------------------------------------------
# 1. MultiViewportGrid observer lifecycle
# ----------------------------------------------------------------------


def test_multiviewport_observer_registration_and_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    _get_qapp()
    call_order: list[str] = []

    class FakeIren:
        def __init__(self) -> None:
            self.added: list[tuple[str, object]] = []
            self.removed: list[int] = []

        def add_observer(self, event_name: str, callback: object) -> int:
            self.added.append((event_name, callback))
            call_order.append("add_observer")
            return 99

        def remove_observer(self, tag: int) -> None:
            self.removed.append(tag)
            call_order.append("remove_observer")

    from PySide6.QtWidgets import QWidget

    class FakePlotter:
        def __init__(self, parent: QWidget | None = None) -> None:
            self.interactor = QWidget(parent)
            self.iren = FakeIren()

        def close(self) -> None:
            call_order.append("plotter_close")

    fake_pvqt = types.ModuleType("pyvistaqt")
    fake_pvqt.QtInteractor = FakePlotter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyvistaqt", fake_pvqt)

    pane = _SubViewportPane(
        0,
        headless=False,
        on_changed=lambda _idx: None,
        on_camera_moved=lambda _idx: None,
    )
    assert pane._iren_observer_tag == 99
    assert len(pane.plotter.iren.added) == 1
    assert pane.plotter.iren.added[0][0] == "EndInteractionEvent"

    pane.close_plotter()
    assert pane.plotter.iren.removed == [99]
    assert pane._iren_observer_tag is None
    assert call_order == ["add_observer", "remove_observer", "plotter_close"]

    # Second close should not call remove_observer again.
    pane.close_plotter()
    assert pane.plotter.iren.removed == [99]

    # Grid shutdown also invokes close_plotter on all panes.
    grid = MultiViewportGrid(headless=False)
    grid.set_layout_kind("1x2", None, grid._base_options, grid._filter)
    assert len(grid.panes) == 2
    tags = [p._iren_observer_tag for p in grid.panes]
    assert tags == [99, 99]
    irens = [p.plotter.iren for p in grid.panes]
    grid.shutdown()
    assert all(iren.removed == [99] for iren in irens)


# ----------------------------------------------------------------------
# 2. ModelEditSession dirty tracking, undo copy, swap cap, alignment
# ----------------------------------------------------------------------


def test_edit_session_dirty_tracking_and_eviction() -> None:
    session = ModelEditSession(_sample_model(), max_history=3)
    assert not session.is_dirty
    assert not session.dirty

    session.assign_member_role(["B1"], "brace")
    assert session.is_dirty
    assert session.dirty

    assert session.undo()
    assert not session.is_dirty

    assert session.redo()
    assert session.is_dirty

    session.mark_saved()
    assert not session.is_dirty

    # Stepping back before saved marker makes session dirty; redoing back clears it.
    assert session.undo()
    assert session.is_dirty
    assert session.redo()
    assert not session.is_dirty

    # Pushing > max_history edits evicts the saved marker and keeps session dirty.
    session.assign_member_role(["C1"], "other")
    session.assign_member_role(["B1"], "beam")
    session.assign_member_role(["B1"], "truss")
    assert session._saved_evicted is True
    assert session.is_dirty


def test_copy_model_for_undo_shares_results_and_caps_model_swaps() -> None:
    model = _sample_model(with_results=True)
    copied = _copy_model_for_undo(model)
    assert copied is not model
    assert copied.results is model.results
    assert copied.nodes is not model.nodes

    session = ModelEditSession(model, max_model_swaps=2)
    for idx in range(4):
        updated = model.model_copy(deep=True)
        updated.meta.project = f"Swap_{idx}"
        session.replace_model(updated, label=f"Swap {idx}")

    swap_count = sum(1 for item in session.undo_stack if isinstance(item, _ModelSwapEdit))
    assert swap_count == 2
    assert session.model.meta.project == "Swap_3"
    last_swap = session.undo_stack[-1]
    assert isinstance(last_swap, _ModelSwapEdit)
    assert last_swap.old_model.results is not None


def test_edit_session_set_member_alignment() -> None:
    session = ModelEditSession(_sample_model())
    orig_axes = session.model.members[1].local_axes

    changed = session.set_member_alignment(
        ["B1"],
        cardinal_point=8,
        beta=90.0,
        offset_local=(0.0, 0.1, -0.05),
    )
    assert changed == 1
    beam = session.model.members[1]
    assert beam.cardinal_point == 8
    assert beam.beta == pytest.approx(90.0)
    assert beam.offset_local == pytest.approx((0.0, 0.1, -0.05))
    assert beam.local_axes != orig_axes

    assert session.undo()
    reverted = session.model.members[1]
    assert reverted.cardinal_point == 10
    assert reverted.beta == pytest.approx(0.0)
    assert reverted.local_axes == orig_axes


# ----------------------------------------------------------------------
# 3. StructAIViewerWindow lifecycle, title, orient reset, DnD, theme & alignment UI
# ----------------------------------------------------------------------


def test_viewer_dirty_title_orient_reset_and_scene_caching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        assert not window.windowTitle().endswith(" *")
        assert window._cached_build_scene is not None
        assert window._cached_populate_plotter is not None

        # Subsequent refresh_scene should reuse cached functions without _import_optional.
        import structai.viewer.app as app_mod

        called_modules: list[str] = []
        orig_import_opt = app_mod._import_optional

        def spy_import(name: str) -> object:
            called_modules.append(name)
            return orig_import_opt(name)

        monkeypatch.setattr(app_mod, "_import_optional", spy_import)
        window.refresh_scene(reset_camera=False)
        assert "structai.viewer.scene" not in called_modules
        assert "structai.viewer.render" not in called_modules

        # Edit marks dirty title "*"; undo & save clear it.
        window.apply_section_to_selected("H400x200", member_ids=["B1"])
        assert window.windowTitle().endswith(" *")
        assert window.undo_edit()
        assert not window.windowTitle().endswith(" *")
        assert window.redo_edit()
        assert window.windowTitle().endswith(" *")

        out_path = tmp_path / "saved_model.usm"
        window.save_model(out_path)
        assert not window.windowTitle().endswith(" *")

        # _orient_widget resets on load_model and on None refresh.
        window._orient_widget = object()
        window.load_model(_sample_model())
        assert window._orient_widget is None

        window._orient_widget = object()
        window._model = None
        window.refresh_scene()
        assert window._orient_widget is None
    finally:
        window.close()


def test_viewer_drag_and_drop_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _get_qapp()
    window = StructAIViewerWindow(headless_test=True)
    try:
        assert window.acceptDrops() is True

        usm_path = tmp_path / "dropped.usm"
        save_usm(_sample_model(), usm_path)
        dxf_path = tmp_path / "plan.dxf"
        dxf_path.write_text("0\nEOF\n", encoding="utf-8")
        vtu_path = tmp_path / "node.vtu"
        vtu_path.write_text("<VTKFile/>", encoding="utf-8")
        txt_path = tmp_path / "ignore.txt"
        txt_path.write_text("ignore", encoding="utf-8")

        def _make_mime(path: Path) -> QMimeData:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            return mime

        mime_usm = _make_mime(usm_path)
        drag_ok = QDragEnterEvent(
            QPointF(10, 10).toPoint(),
            Qt.DropAction.CopyAction,
            mime_usm,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dragEnterEvent(drag_ok)
        assert drag_ok.isAccepted()

        mime_txt = _make_mime(txt_path)
        drag_bad = QDragEnterEvent(
            QPointF(10, 10).toPoint(),
            Qt.DropAction.CopyAction,
            mime_txt,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dragEnterEvent(drag_bad)
        assert not drag_bad.isAccepted()

        # .usm -> load_model
        load_calls: list[Path] = []
        orig_load = window.load_model

        def spy_load(model: UsmModel, path: str | Path | None = None, **kw: object) -> object:
            if path is not None:
                load_calls.append(Path(path))
            return orig_load(model, path=path, **kw)

        monkeypatch.setattr(window, "load_model", spy_load)
        drop_usm = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime_usm,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dropEvent(drop_usm)
        assert load_calls == [usm_path]

        # .dxf -> switch doc_tabs to index 3 and load underlay on layout2d_widget
        tab_indices: list[int] = []
        underlay_calls: list[Path] = []
        monkeypatch.setattr(
            window.doc_tabs,
            "set_current_index",
            lambda idx: tab_indices.append(idx),
        )
        import structai.viewer.layout2d as l2d_mod

        fake_doc = SimpleNamespace(segment_count=4, layers={"WALL": object()})
        monkeypatch.setattr(
            l2d_mod,
            "load_underlay",
            lambda p: underlay_calls.append(Path(p)) or fake_doc,
        )
        set_underlay_mock = MagicMock()
        monkeypatch.setattr(window.doc_tabs.layout2d_widget, "set_underlay", set_underlay_mock)
        mime_dxf = _make_mime(dxf_path)
        drop_dxf = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime_dxf,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dropEvent(drop_dxf)
        assert tab_indices == [window.doc_tabs._layout2d_tab_index]
        assert underlay_calls == [dxf_path]
        set_underlay_mock.assert_called_once_with(fake_doc, fit_view=True)

        # .vtu -> load_vtu_file
        vtu_mock = MagicMock(return_value=True)
        monkeypatch.setattr(window, "load_vtu_file", vtu_mock)
        mime_vtu = _make_mime(vtu_path)
        drop_vtu = QDropEvent(
            QPointF(10, 10),
            Qt.DropAction.CopyAction,
            mime_vtu,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dropEvent(drop_vtu)
        vtu_mock.assert_called_once()
        assert Path(vtu_mock.call_args.args[0]) == vtu_path
    finally:
        window.close()


def test_close_event_cancels_copilot_and_prompts_when_dirty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    cancel_mock = MagicMock()
    window._copilot_controller = SimpleNamespace(cancel=cancel_mock)
    window.close()
    cancel_mock.assert_called_once()

    # Non-headless dirty close should prompt and honour No vs Yes.
    win2 = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    win2._headless = False
    win2.apply_section_to_selected("H400x200", member_ids=["B1"])
    assert win2.edit_session is not None and win2.edit_session.is_dirty

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_kw: QMessageBox.StandardButton.No,
    )
    assert win2.close() is False

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_a, **_kw: QMessageBox.StandardButton.Yes,
    )
    win2._headless = True  # restore headless before actual teardown
    win2.close()


def test_workbench_apply_theme_and_alignment_button() -> None:
    _get_qapp()
    panel = ManualOpsPanel()
    report = SimpleNamespace(
        steel_checks=[
            SimpleNamespace(
                member_id="C1",
                section_id="H400x200",
                role="column",
                governing_ratio=1.2,
                status="FAIL",
            ),
            SimpleNamespace(
                member_id="B1",
                section_id="H400x200",
                role="beam",
                governing_ratio=0.6,
                status="PASS",
            ),
        ],
        rc_checks=[],
    )
    panel.apply_theme(True)
    assert panel._light_theme is True
    panel.populate_code_table(report)
    light_tokens = get_theme_tokens(True)
    assert panel.code_table.item(0, 3).background().color() == QColor(light_tokens["status_err_bg"])
    assert panel.code_table.item(1, 3).background().color() == QColor(light_tokens["status_ok_bg"])

    panel.apply_theme(False)
    dark_tokens = get_theme_tokens(False)
    assert panel.code_table.item(0, 3).background().color() == QColor(dark_tokens["status_err_bg"])

    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        window.workbench_panel.search_edit.setText("B1")
        idx_cp = window.workbench_panel.edit_cardinal_combo.findData(8)
        assert idx_cp >= 0
        window.workbench_panel.edit_cardinal_combo.setCurrentIndex(idx_cp)
        window.workbench_panel.edit_beta_spin.setValue(45.0)
        window.workbench_panel.apply_alignment_btn.click()

        beam = window._model.members[1]
        assert beam.cardinal_point == 8
        assert beam.beta == pytest.approx(45.0)
    finally:
        window.close()


def test_new_model_header_button_and_shortcut_action(tmp_path: Path) -> None:
    _get_qapp()
    fake_path = tmp_path / "existing.usm"
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    window.load_model(_sample_model(), path=fake_path)
    try:
        assert hasattr(window.header_bar, "new_btn")
        assert hasattr(window, "action_new")
        assert window.action_new.shortcut().toString() == "Ctrl+N"
        assert window._model_path == fake_path

        window.doc_tabs.show_layout2d_tab()
        window.apply_section_to_selected("H400x200", member_ids=["B1"])
        assert window.edit_session is not None and window.edit_session.is_dirty

        window.header_bar.new_btn.click()
        assert window._model is not None
        assert len(window._model.nodes) == 0
        assert len(window._model.members) == 0
        assert len(window._model.areas) == 0
        assert window._model_path is None
        assert window.edit_session is not None and window.edit_session.is_dirty is False
        assert "Untitled_Model" in window.windowTitle()
        assert window.windowTitle().endswith("Untitled_Model")
        assert window.doc_tabs.is_layout2d_tab_active() is True
    finally:
        window.close()


def test_unsaved_prompts_for_dirty_edit_and_unsaved_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QFileDialog

    _get_qapp()
    win = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    win._headless = False
    try:
        # Mark as unsaved imported project (e.g. .ydb imported without saving .usm)
        win._unsaved_import = True
        win._update_window_title()
        assert win.windowTitle().endswith(" *")
        assert not win.header_bar.dirty_dot.isHidden()

        prompts: list[str] = []

        def _cancel_prompt(_parent: object, title: str, text: str, *_a: object) -> QMessageBox.StandardButton:
            prompts.append(f"{title}:{text}")
            return QMessageBox.StandardButton.Cancel

        monkeypatch.setattr(QMessageBox, "question", _cancel_prompt)

        # Cancel aborts close-project, new-model, open-dialog, import-ydb, recent-file
        win._on_close_model_action()
        assert win._model is not None

        win._on_new_model_action()
        assert win._model is not None and len(win._model.members) == 2

        open_called: list[bool] = []
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *_a, **_kw: open_called.append(True) or ("", ""),
        )
        win._on_open_dialog()
        win._on_import_yjk_ydb_dialog()
        assert open_called == []

        dummy_usm = tmp_path / "other.usm"
        save_usm(_sample_model(), dummy_usm)
        win._open_recent_file(str(dummy_usm))
        assert win._unsaved_import is True
        assert len(prompts) == 5

        # Choose Save -> saves via Save As dialog, clears dirty state, and closes project cleanly
        out_path = tmp_path / "saved_from_prompt.usm"
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *_a, **_kw: QMessageBox.StandardButton.Save,
        )
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *_a, **_kw: (str(out_path), "StructAI USM (*.usm)"),
        )
        win._on_close_model_action()
        assert out_path.is_file()
        assert win._model is None
    finally:
        win._headless = True
        win.close()
