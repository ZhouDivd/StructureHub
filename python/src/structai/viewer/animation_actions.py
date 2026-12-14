"""Deformed and modal animation playback actions for ``StructAIViewerWindow``."""

from __future__ import annotations

import math

from PySide6.QtWidgets import QStyle

from structai.viewer.state import ViewerMode


class AnimationActionsMixin:
    """Mixin providing deformed/modal animation transport controls and frame stepping."""

    def _update_anim_bar_state(self) -> None:
        if not hasattr(self, "anim_bar"):
            return
        can_anim = (
            self._model is not None
            and self._options.mode in (ViewerMode.DEFORMED, ViewerMode.MODAL)
        )
        self.anim_bar.setVisible(can_anim)
        self.anim_bar.setEnabled(can_anim)
        if can_anim and hasattr(self.anim_bar, "reposition_in_host"):
            self.anim_bar.reposition_in_host()
        if not can_anim and self._anim_playing:
            self.stop_animation(refresh=False)

    def set_animation_frame(self, k: int) -> None:
        """Advance or scrub the deformation/modal animation to frame ``k``."""
        n = max(1, int(self._anim_frames))
        frame = int(k) % n
        self._anim_frame = frame
        if self._options.mode == ViewerMode.MODAL:
            factor = math.sin(2.0 * math.pi * frame / n)
        else:
            factor = 0.5 * (1.0 - math.cos(2.0 * math.pi * frame / n))
        self._options.animation_factor = float(max(-1.0, min(1.0, factor)))

        if hasattr(self, "anim_slider"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(frame)
                self.anim_frame_label.setText(f"帧 {frame}/{n}")
            finally:
                self._updating_controls = was_updating

        if self._model is not None:
            self._refresh_active_view(preserve_camera=True)

    def start_animation(self) -> None:
        """Start periodic playback for deformed/modal animation."""
        if self._model is None or self._options.mode not in (ViewerMode.DEFORMED, ViewerMode.MODAL):
            return
        self._anim_playing = True
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("暂停")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause)
            )
        speed = (
            float(self.anim_speed_combo.currentData() or 1.0)
            if hasattr(self, "anim_speed_combo")
            else 1.0
        )
        interval = max(20, int(round(80.0 / max(speed, 0.25))))
        self._anim_timer.start(interval)

    def stop_animation(self, *, refresh: bool = True) -> None:
        """Stop animation playback and restore ``animation_factor = 1.0``."""
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        self._anim_playing = False
        self._anim_frame = 0
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("播放")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
            )
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(0)
                self.anim_frame_label.setText(f"帧 0/{self._anim_frames}")
            finally:
                self._updating_controls = was_updating

        needs_reset = abs(float(self._options.animation_factor) - 1.0) > 1e-9
        self._options.animation_factor = 1.0
        if refresh and needs_reset and self._model is not None:
            self._refresh_active_view(preserve_camera=True)

    def _on_anim_toggle_clicked(self) -> None:
        if self._anim_playing:
            self.stop_animation(refresh=True)
        else:
            self.start_animation()

    def _on_anim_slider_changed(self, value: int) -> None:
        if self._updating_controls:
            return
        self.set_animation_frame(value)

    def _on_anim_speed_changed(self) -> None:
        if self._anim_playing:
            speed = float(self.anim_speed_combo.currentData() or 1.0)
            self._anim_timer.setInterval(max(20, int(round(80.0 / max(speed, 0.25)))))

    def _on_anim_tick(self) -> None:
        if not self._anim_playing:
            return
        self.set_animation_frame((self._anim_frame + 1) % self._anim_frames)


__all__ = ["AnimationActionsMixin"]
