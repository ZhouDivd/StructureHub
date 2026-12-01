"""Read-only DXF & vector PDF underlay engine with coordinate calibration and layer controls."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np

_INSUNITS_TO_METERS: dict[int, float] = {
    1: 0.0254,  # Inches
    2: 0.3048,  # Feet
    3: 1609.344,  # Miles
    4: 0.001,  # Millimeters
    5: 0.01,  # Centimeters
    6: 1.0,  # Meters
    7: 1000.0,  # Kilometers
    10: 0.9144,  # Yards
    14: 0.1,  # Decimeters
}

_ACI_COLORS: dict[int, str] = {
    1: "#ef4444",
    2: "#eab308",
    3: "#22c55e",
    4: "#06b6d4",
    5: "#3b82f6",
    6: "#d946ef",
    7: "#94a3b8",
    8: "#64748b",
    9: "#cbd5e1",
}


def _resolve_dxf_color(entity: object, doc: object | None = None) -> str:
    """Resolve an ezdxf entity or layer color to a CSS ``#rrggbb`` hex string."""
    dxf = getattr(entity, "dxf", None)
    if dxf is not None:
        true_color = getattr(dxf, "true_color", None)
        if isinstance(true_color, int) and true_color > 0:
            return f"#{true_color & 0xFFFFFF:06x}"
        aci = int(getattr(dxf, "color", 256) or 256)
        if aci == 256 and doc is not None:
            layer_name = str(getattr(dxf, "layer", "0") or "0")
            try:
                layer = doc.layers.get(layer_name)  # type: ignore[attr-defined]
                aci = int(getattr(layer.dxf, "color", 7) or 7)
            except Exception:
                aci = 7
        if aci in _ACI_COLORS:
            return _ACI_COLORS[aci]
        try:
            from ezdxf.colors import aci2rgb

            r, g, b = aci2rgb(abs(aci) % 256)
            return f"#{r:02x}{g:02x}{b:02x}"
        except Exception:
            pass
    return "#64748b"


def _dim_hex(color: str) -> str:
    """Return a muted gray-tinted hex color for dimmed underlay layers."""
    raw = color.lstrip("#")
    if len(raw) != 6:
        return "#64748b"
    try:
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return "#64748b"
    lum = int(0.299 * r + 0.587 * g + 0.114 * b)
    muted = max(72, min(148, int(lum * 0.55 + 52)))
    return f"#{muted:02x}{muted:02x}{muted:02x}"


@dataclass(frozen=True)
class UnderlaySegment:
    """Single 2D vector line segment extracted from a DXF or PDF underlay."""

    layer: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    color: str = "#64748b"


@dataclass(frozen=True)
class UnderlayText:
    """2D annotation text extracted from a DXF or PDF underlay."""

    layer: str
    text: str
    position: tuple[float, float]
    height_m: float = 0.3
    rotation_deg: float = 0.0
    color: str = "#94a3b8"


@dataclass
class UnderlayLayerState:
    """Per-layer visibility, dimming, and opacity state for underlay rendering."""

    name: str
    visible: bool = True
    dimmed: bool = False
    color: str = "#64748b"
    opacity: float = 0.65
    segment_count: int = 0
    text_count: int = 0

    @property
    def effective_color(self) -> str:
        return _dim_hex(self.color) if self.dimmed else self.color


@dataclass
class AffineTransform2D:
    """2D similarity transform: scale + rotation about ``(origin_x, origin_y)`` + translation."""

    scale: float = 1.0
    rotation_deg: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    origin_x: float = 0.0
    origin_y: float = 0.0

    def apply_point(self, x: float, y: float) -> tuple[float, float]:
        rad = math.radians(self.rotation_deg)
        c = math.cos(rad) * self.scale
        s = math.sin(rad) * self.scale
        tx = x - self.origin_x
        ty = y - self.origin_y
        return (self.origin_x + c * tx - s * ty + self.dx, self.origin_y + s * tx + c * ty + self.dy)

    def apply_points_array(self, pts: np.ndarray) -> np.ndarray:
        """Vectorized transform on an ``(N, 2)`` float64 array."""
        if pts.size == 0:
            return pts.copy()
        if (
            abs(self.scale - 1.0) < 1e-12
            and abs(self.rotation_deg) < 1e-12
            and abs(self.dx) < 1e-12
            and abs(self.dy) < 1e-12
        ):
            return pts.astype(np.float64, copy=True)
        rad = math.radians(self.rotation_deg)
        c = math.cos(rad) * self.scale
        s = math.sin(rad) * self.scale
        rel_x = pts[:, 0] - self.origin_x
        rel_y = pts[:, 1] - self.origin_y
        out = np.empty_like(pts, dtype=np.float64)
        out[:, 0] = self.origin_x + c * rel_x - s * rel_y + self.dx
        out[:, 1] = self.origin_y + s * rel_x + c * rel_y + self.dy
        return out

    def apply_segments_array(self, segs: np.ndarray) -> np.ndarray:
        """Vectorized transform on an ``(N, 4)`` float64 array ``[x1, y1, x2, y2]``."""
        if segs.size == 0:
            return segs.copy()
        if (
            abs(self.scale - 1.0) < 1e-12
            and abs(self.rotation_deg) < 1e-12
            and abs(self.dx) < 1e-12
            and abs(self.dy) < 1e-12
        ):
            return segs.astype(np.float64, copy=True)
        rad = math.radians(self.rotation_deg)
        c = math.cos(rad) * self.scale
        s = math.sin(rad) * self.scale
        rx1 = segs[:, 0] - self.origin_x
        ry1 = segs[:, 1] - self.origin_y
        rx2 = segs[:, 2] - self.origin_x
        ry2 = segs[:, 3] - self.origin_y
        out = np.empty_like(segs, dtype=np.float64)
        out[:, 0] = self.origin_x + c * rx1 - s * ry1 + self.dx
        out[:, 1] = self.origin_y + s * rx1 + c * ry1 + self.dy
        out[:, 2] = self.origin_x + c * rx2 - s * ry2 + self.dx
        out[:, 3] = self.origin_y + s * rx2 + c * ry2 + self.dy
        return out

    @classmethod
    def from_base_point(
        cls,
        src_base: tuple[float, float],
        dst_base: tuple[float, float],
        *,
        rotation_deg: float = 0.0,
        scale: float = 1.0,
    ) -> AffineTransform2D:
        """Align ``src_base`` onto ``dst_base`` with optional rotation and uniform scale."""
        return cls(
            scale=float(scale),
            rotation_deg=float(rotation_deg),
            dx=float(dst_base[0]) - float(src_base[0]),
            dy=float(dst_base[1]) - float(src_base[1]),
            origin_x=float(src_base[0]),
            origin_y=float(src_base[1]),
        )

    @classmethod
    def from_two_point_calibration(
        cls,
        src_p1: tuple[float, float],
        src_p2: tuple[float, float],
        dst_p1: tuple[float, float],
        dst_p2: tuple[float, float],
    ) -> AffineTransform2D:
        """Compute scale, rotation, and translation mapping ``src_p1..p2`` onto ``dst_p1..p2``."""
        sdx = float(src_p2[0]) - float(src_p1[0])
        sdy = float(src_p2[1]) - float(src_p1[1])
        ddx = float(dst_p2[0]) - float(dst_p1[0])
        ddy = float(dst_p2[1]) - float(dst_p1[1])
        s_len = math.hypot(sdx, sdy)
        d_len = math.hypot(ddx, ddy)
        if s_len <= 1e-12 or d_len <= 1e-12:
            raise ValueError("Two calibration points must be distinct.")
        scale = d_len / s_len
        rot_deg = math.degrees(math.atan2(ddy, ddx) - math.atan2(sdy, sdx))
        return cls.from_base_point(src_p1, dst_p1, rotation_deg=rot_deg, scale=scale)


@dataclass
class UnderlayDocument:
    """In-memory vector underlay packed in NumPy buffers for fast rendering & snapping."""

    source_path: str
    source_format: str
    unit_scale_to_m: float
    _raw_segments: np.ndarray = field(default_factory=lambda: np.empty((0, 4), dtype=np.float64))
    _segment_layer_ids: np.ndarray = field(default_factory=lambda: np.empty((0,), dtype=np.int32))
    _layer_names: list[str] = field(default_factory=list)
    layers: dict[str, UnderlayLayerState] = field(default_factory=dict)
    texts: list[UnderlayText] = field(default_factory=list)
    transform: AffineTransform2D = field(default_factory=AffineTransform2D)
    global_opacity: float = 0.65
    global_dimmed: bool = False

    @classmethod
    def from_segments(
        cls,
        *,
        source_path: str,
        source_format: str,
        unit_scale_to_m: float,
        segments: np.ndarray | list[UnderlaySegment],
        segment_layer_names: list[str] | None = None,
        layer_colors: dict[str, str] | None = None,
        texts: list[UnderlayText] | None = None,
    ) -> UnderlayDocument:
        """Build an ``UnderlayDocument`` from either a NumPy array or ``UnderlaySegment`` list."""
        layer_colors = dict(layer_colors or {})
        texts_list = list(texts or [])
        layer_names: list[str] = []
        layer_index: dict[str, int] = {}

        def _get_layer_id(name: str, color_hint: str = "#64748b") -> int:
            norm = (name or "0").strip() or "0"
            if norm not in layer_index:
                layer_index[norm] = len(layer_names)
                layer_names.append(norm)
                layer_colors.setdefault(norm, color_hint)
            return layer_index[norm]

        if isinstance(segments, np.ndarray):
            raw_segs = np.asarray(segments, dtype=np.float64).reshape(-1, 4)
            if segment_layer_names is None:
                default_id = _get_layer_id("0")
                seg_lids = np.full((len(raw_segs),), default_id, dtype=np.int32)
            else:
                if len(segment_layer_names) != len(raw_segs):
                    raise ValueError("segment_layer_names length must match segments rows.")
                seg_lids = np.fromiter(
                    (_get_layer_id(nm) for nm in segment_layer_names),
                    dtype=np.int32,
                    count=len(raw_segs),
                )
        else:
            n = len(segments)
            raw_segs = np.empty((n, 4), dtype=np.float64)
            seg_lids = np.empty((n,), dtype=np.int32)
            for idx, seg in enumerate(segments):
                raw_segs[idx, 0] = seg.p1[0]
                raw_segs[idx, 1] = seg.p1[1]
                raw_segs[idx, 2] = seg.p2[0]
                raw_segs[idx, 3] = seg.p2[1]
                seg_lids[idx] = _get_layer_id(seg.layer, seg.color)

        for txt in texts_list:
            _get_layer_id(txt.layer, txt.color)

        seg_counts = (
            np.bincount(seg_lids, minlength=len(layer_names))
            if len(seg_lids)
            else np.zeros(len(layer_names), dtype=int)
        )
        txt_counts: dict[str, int] = {}
        for txt in texts_list:
            nm = (txt.layer or "0").strip() or "0"
            txt_counts[nm] = txt_counts.get(nm, 0) + 1

        layers_dict: dict[str, UnderlayLayerState] = {}
        for i, nm in enumerate(layer_names):
            layers_dict[nm] = UnderlayLayerState(
                name=nm,
                visible=True,
                dimmed=False,
                color=layer_colors.get(nm, "#64748b"),
                opacity=0.65,
                segment_count=int(seg_counts[i]),
                text_count=txt_counts.get(nm, 0),
            )

        return cls(
            source_path=source_path,
            source_format=source_format,
            unit_scale_to_m=float(unit_scale_to_m),
            _raw_segments=raw_segs,
            _segment_layer_ids=seg_lids,
            _layer_names=layer_names,
            layers=layers_dict,
            texts=texts_list,
        )

    @property
    def segment_count(self) -> int:
        return int(len(self._raw_segments))

    def set_layer_visible(self, layer: str, visible: bool) -> None:
        if layer in self.layers:
            self.layers[layer].visible = bool(visible)

    def set_layer_dimmed(self, layer: str, dimmed: bool) -> None:
        if layer in self.layers:
            self.layers[layer].dimmed = bool(dimmed)

    def set_all_dimmed(self, dimmed: bool) -> None:
        self.global_dimmed = bool(dimmed)
        for st in self.layers.values():
            st.dimmed = bool(dimmed)

    def set_global_opacity(self, opacity: float) -> None:
        clamped = max(0.10, min(1.00, float(opacity)))
        self.global_opacity = clamped
        for st in self.layers.values():
            st.opacity = clamped

    def reset_transform(self) -> None:
        self.transform = AffineTransform2D()

    def apply_base_alignment(
        self,
        src_base: tuple[float, float],
        dst_base: tuple[float, float],
        *,
        rotation_deg: float = 0.0,
        scale: float = 1.0,
    ) -> AffineTransform2D:
        self.transform = AffineTransform2D.from_base_point(
            src_base, dst_base, rotation_deg=rotation_deg, scale=scale
        )
        return self.transform

    def apply_two_point_calibration(
        self,
        src_p1: tuple[float, float],
        src_p2: tuple[float, float],
        dst_p1: tuple[float, float],
        dst_p2: tuple[float, float],
    ) -> AffineTransform2D:
        self.transform = AffineTransform2D.from_two_point_calibration(src_p1, src_p2, dst_p1, dst_p2)
        return self.transform

    def visible_mask(self) -> np.ndarray:
        if not self._layer_names or len(self._segment_layer_ids) == 0:
            return np.zeros((len(self._raw_segments),), dtype=bool)
        vis_lookup = np.array([self.layers[nm].visible for nm in self._layer_names], dtype=bool)
        if bool(np.all(vis_lookup)):
            return np.ones((len(self._raw_segments),), dtype=bool)
        return vis_lookup[self._segment_layer_ids]

    def visible_segments_array(self) -> np.ndarray:
        """Return transformed ``(M, 4)`` float64 segment array for all visible layers."""
        if len(self._raw_segments) == 0:
            return np.empty((0, 4), dtype=np.float64)
        mask = self.visible_mask()
        subset = self._raw_segments if bool(np.all(mask)) else self._raw_segments[mask]
        return self.transform.apply_segments_array(subset)

    def visible_segment_layers(self) -> list[str]:
        if len(self._raw_segments) == 0:
            return []
        mask = self.visible_mask()
        lids = self._segment_layer_ids if bool(np.all(mask)) else self._segment_layer_ids[mask]
        return [self._layer_names[int(i)] for i in lids]

    def iter_visible_segments(self) -> list[UnderlaySegment]:
        arr = self.visible_segments_array()
        layers = self.visible_segment_layers()
        return [
            UnderlaySegment(
                layer=layers[i],
                p1=(float(arr[i, 0]), float(arr[i, 1])),
                p2=(float(arr[i, 2]), float(arr[i, 3])),
                color=self.layers[layers[i]].effective_color,
            )
            for i in range(len(arr))
        ]

    def visible_texts(self) -> list[UnderlayText]:
        out: list[UnderlayText] = []
        for t in self.texts:
            st = self.layers.get(t.layer)
            if st is not None and not st.visible:
                continue
            px, py = self.transform.apply_point(t.position[0], t.position[1])
            out.append(
                UnderlayText(
                    layer=t.layer,
                    text=t.text,
                    position=(px, py),
                    height_m=t.height_m * self.transform.scale,
                    rotation_deg=t.rotation_deg + self.transform.rotation_deg,
                    color=st.effective_color if st is not None else t.color,
                )
            )
        return out

    def bounds(self) -> tuple[float, float, float, float] | None:
        arr = self.visible_segments_array()
        if len(arr) == 0:
            return None
        xs = np.concatenate([arr[:, 0], arr[:, 2]])
        ys = np.concatenate([arr[:, 1], arr[:, 3]])
        return (float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max()))


@runtime_checkable
class UnderlayReader(Protocol):
    """Protocol for read-only architectural/MEP underlay file readers."""

    def read(self, path: str | Path, **kwargs: object) -> UnderlayDocument: ...


def _tessellate_arc_segments(
    center: tuple[float, float],
    radius: float,
    start_deg: float,
    end_deg: float,
    *,
    num_steps: int = 24,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    if radius <= 1e-12:
        return []
    span = (end_deg - start_deg) % 360.0
    if span <= 1e-6:
        span = 360.0
    steps = max(4, int(math.ceil(num_steps * (span / 360.0))))
    pts = [
        (
            center[0] + radius * math.cos(math.radians(start_deg + span * i / steps)),
            center[1] + radius * math.sin(math.radians(start_deg + span * i / steps)),
        )
        for i in range(steps + 1)
    ]
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


def _bulge_arc_points(
    p1: tuple[float, float],
    p2: tuple[float, float],
    bulge: float,
    steps: int = 12,
) -> list[tuple[float, float]]:
    if abs(bulge) <= 1e-9:
        return [p1, p2]
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    chord = math.hypot(dx, dy)
    if chord <= 1e-12:
        return [p1]
    theta = 4.0 * math.atan(bulge)
    r = abs(chord / (2.0 * math.sin(theta / 2.0)))
    ang_chord = math.atan2(dy, dx)
    offset = (r * math.cos(theta / 2.0)) * (1.0 if bulge > 0 else -1.0)
    mx = 0.5 * (p1[0] + p2[0]) - offset * math.sin(ang_chord)
    my = 0.5 * (p1[1] + p2[1]) + offset * math.cos(ang_chord)
    a1 = math.atan2(p1[1] - my, p1[0] - mx)
    out: list[tuple[float, float]] = []
    for i in range(steps + 1):
        ang = a1 + theta * (i / steps)
        out.append((mx + r * math.cos(ang), my + r * math.sin(ang)))
    return out


class DxfUnderlayReader:
    """Parse DXF vectors, blocks (``INSERT``), and text into an :class:`UnderlayDocument`."""

    def read(
        self,
        path: str | Path,
        *,
        unit_scale: float | None = None,
        arc_steps: int = 24,
        max_insert_depth: int = 6,
    ) -> UnderlayDocument:
        import ezdxf

        resolved = Path(path).resolve()
        doc = ezdxf.readfile(str(resolved))
        msp = doc.modelspace()

        raw_segments: list[tuple[str, float, float, float, float]] = []
        raw_texts: list[UnderlayText] = []
        layer_colors: dict[str, str] = {}

        for layer in doc.layers:
            nm = str(layer.dxf.name or "0")
            layer_colors[nm] = _resolve_dxf_color(layer, doc)

        def _extract_entity(ent: object, depth: int, parent_layer: str | None) -> None:
            etype = ent.dxftype()  # type: ignore[attr-defined]
            ent_layer = str(getattr(ent.dxf, "layer", "0") or "0")  # type: ignore[attr-defined]
            layer_name = parent_layer if (ent_layer == "0" and parent_layer) else ent_layer
            layer_colors.setdefault(layer_name, _resolve_dxf_color(ent, doc))

            if etype == "INSERT":
                if depth >= max_insert_depth:
                    return
                try:
                    for sub in ent.virtual_entities():  # type: ignore[attr-defined]
                        _extract_entity(sub, depth + 1, layer_name)
                except Exception:
                    return
                return

            if etype == "LINE":
                s = ent.dxf.start  # type: ignore[attr-defined]
                e = ent.dxf.end  # type: ignore[attr-defined]
                raw_segments.append((layer_name, float(s.x), float(s.y), float(e.x), float(e.y)))
            elif etype == "LWPOLYLINE":
                pts = list(ent.get_points("xyb"))  # type: ignore[attr-defined]
                closed = bool(getattr(ent, "closed", False))
                n = len(pts)
                if n < 2:
                    return
                limit = n if closed else n - 1
                for i in range(limit):
                    x1, y1, bulge = pts[i]
                    x2, y2, _ = pts[(i + 1) % n]
                    arc_pts = _bulge_arc_points((float(x1), float(y1)), (float(x2), float(y2)), float(bulge))
                    for j in range(len(arc_pts) - 1):
                        raw_segments.append(
                            (layer_name, arc_pts[j][0], arc_pts[j][1], arc_pts[j + 1][0], arc_pts[j + 1][1])
                        )
            elif etype == "POLYLINE":
                try:
                    verts = [(float(p[0]), float(p[1])) for p in ent.points()]  # type: ignore[attr-defined]
                except Exception:
                    return
                closed = bool(getattr(ent, "is_closed", False))
                n = len(verts)
                limit = n if closed else n - 1
                for i in range(limit):
                    p1, p2 = verts[i], verts[(i + 1) % n]
                    raw_segments.append((layer_name, p1[0], p1[1], p2[0], p2[1]))
            elif etype == "CIRCLE":
                c = ent.dxf.center  # type: ignore[attr-defined]
                r = float(ent.dxf.radius)  # type: ignore[attr-defined]
                for p1, p2 in _tessellate_arc_segments(
                    (float(c.x), float(c.y)), r, 0.0, 360.0, num_steps=arc_steps
                ):
                    raw_segments.append((layer_name, p1[0], p1[1], p2[0], p2[1]))
            elif etype == "ARC":
                c = ent.dxf.center  # type: ignore[attr-defined]
                r = float(ent.dxf.radius)  # type: ignore[attr-defined]
                sa = float(ent.dxf.start_angle)  # type: ignore[attr-defined]
                ea = float(ent.dxf.end_angle)  # type: ignore[attr-defined]
                for p1, p2 in _tessellate_arc_segments(
                    (float(c.x), float(c.y)), r, sa, ea, num_steps=arc_steps
                ):
                    raw_segments.append((layer_name, p1[0], p1[1], p2[0], p2[1]))
            elif etype == "TEXT":
                ins = getattr(ent.dxf, "insert", None)  # type: ignore[attr-defined]
                txt = str(getattr(ent.dxf, "text", "") or "").strip()  # type: ignore[attr-defined]
                if ins is not None and txt:
                    raw_texts.append(
                        UnderlayText(
                            layer=layer_name,
                            text=txt,
                            position=(float(ins.x), float(ins.y)),
                            height_m=float(getattr(ent.dxf, "height", 250.0) or 250.0),  # type: ignore[attr-defined]
                            rotation_deg=float(getattr(ent.dxf, "rotation", 0.0) or 0.0),  # type: ignore[attr-defined]
                            color=layer_colors.get(layer_name, "#94a3b8"),
                        )
                    )
            elif etype == "MTEXT":
                ins = getattr(ent.dxf, "insert", None)  # type: ignore[attr-defined]
                try:
                    txt = str(ent.plain_text() or "").strip()  # type: ignore[attr-defined]
                except Exception:
                    txt = str(getattr(ent, "text", "") or "").strip()
                if ins is not None and txt:
                    raw_texts.append(
                        UnderlayText(
                            layer=layer_name,
                            text=txt,
                            position=(float(ins.x), float(ins.y)),
                            height_m=float(getattr(ent.dxf, "char_height", 250.0) or 250.0),  # type: ignore[attr-defined]
                            rotation_deg=float(getattr(ent.dxf, "rotation", 0.0) or 0.0),  # type: ignore[attr-defined]
                            color=layer_colors.get(layer_name, "#94a3b8"),
                        )
                    )

        for ent in msp:
            _extract_entity(ent, 0, None)

        if unit_scale is not None:
            scale_m = float(unit_scale)
        else:
            insunits = int(doc.header.get("$INSUNITS", 0) or 0)
            if insunits in _INSUNITS_TO_METERS:
                scale_m = _INSUNITS_TO_METERS[insunits]
            elif raw_segments:
                xs = [r[1] for r in raw_segments] + [r[3] for r in raw_segments]
                ys = [r[2] for r in raw_segments] + [r[4] for r in raw_segments]
                span = max(max(xs) - min(xs), max(ys) - min(ys))
                scale_m = 0.001 if span > 500.0 else 1.0
            else:
                scale_m = 1.0

        arr = np.empty((len(raw_segments), 4), dtype=np.float64)
        layer_names: list[str] = []
        for idx, (lnm, x1, y1, x2, y2) in enumerate(raw_segments):
            arr[idx, 0] = x1 * scale_m
            arr[idx, 1] = y1 * scale_m
            arr[idx, 2] = x2 * scale_m
            arr[idx, 3] = y2 * scale_m
            layer_names.append(lnm)

        scaled_texts = [
            UnderlayText(
                layer=t.layer,
                text=t.text,
                position=(t.position[0] * scale_m, t.position[1] * scale_m),
                height_m=t.height_m * scale_m,
                rotation_deg=t.rotation_deg,
                color=t.color,
            )
            for t in raw_texts
        ]

        return UnderlayDocument.from_segments(
            source_path=str(resolved),
            source_format="dxf",
            unit_scale_to_m=scale_m,
            segments=arr,
            segment_layer_names=layer_names,
            layer_colors=layer_colors,
            texts=scaled_texts,
        )


def _sample_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 8,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3 * (mt**2) * t * p1[0] + 3 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3 * (mt**2) * t * p1[1] + 3 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _pdf_rgb_to_hex(rgb: object) -> str:
    if isinstance(rgb, (tuple, list)) and len(rgb) >= 3:
        r = max(0, min(255, int(round(float(rgb[0]) * 255))))
        g = max(0, min(255, int(round(float(rgb[1]) * 255))))
        b = max(0, min(255, int(round(float(rgb[2]) * 255))))
        return f"#{r:02x}{g:02x}{b:02x}"
    return "#64748b"


class PdfUnderlayReader:
    """Parse vector paths and text annotations from architectural/MEP PDFs via PyMuPDF."""

    def read(
        self,
        path: str | Path,
        *,
        page_index: int = 0,
        drawing_scale: float = 100.0,
        bezier_steps: int = 8,
    ) -> UnderlayDocument:
        import fitz

        resolved = Path(path).resolve()
        doc = fitz.open(str(resolved))
        try:
            if page_index < 0 or page_index >= len(doc):
                raise IndexError(f"PDF page_index={page_index} out of range (0..{len(doc) - 1}).")
            page = doc[page_index]
            page_h = float(page.rect.height)
            # 1 PDF point = 1/72 inch = 0.0254/72 m on paper; multiply by drawing_scale (e.g. 1:100)
            unit_scale = (0.0254 / 72.0) * float(drawing_scale)

            def _to_m(pt: object) -> tuple[float, float]:
                px = float(pt[0])  # type: ignore[index]
                py = page_h - float(pt[1])  # type: ignore[index]
                return (px * unit_scale, py * unit_scale)

            raw_segs: list[tuple[str, float, float, float, float]] = []
            layer_colors: dict[str, str] = {}

            for drawing in page.get_drawings():
                layer_name = str(drawing.get("layer") or "PDF_VECTOR")
                color_hex = _pdf_rgb_to_hex(drawing.get("color") or drawing.get("fill"))
                layer_colors.setdefault(layer_name, color_hex)
                for item in drawing.get("items", []):
                    op = item[0]
                    if op == "l":
                        p1 = _to_m(item[1])
                        p2 = _to_m(item[2])
                        raw_segs.append((layer_name, p1[0], p1[1], p2[0], p2[1]))
                    elif op == "re":
                        rect = item[1]
                        corners = [
                            _to_m((rect.x0, rect.y0)),
                            _to_m((rect.x1, rect.y0)),
                            _to_m((rect.x1, rect.y1)),
                            _to_m((rect.x0, rect.y1)),
                        ]
                        for i in range(4):
                            a, b = corners[i], corners[(i + 1) % 4]
                            raw_segs.append((layer_name, a[0], a[1], b[0], b[1]))
                    elif op == "c":
                        pts = _sample_cubic_bezier(
                            _to_m(item[1]),
                            _to_m(item[2]),
                            _to_m(item[3]),
                            _to_m(item[4]),
                            steps=bezier_steps,
                        )
                        for i in range(len(pts) - 1):
                            raw_segs.append((layer_name, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))
                    elif op == "qu":
                        quad = item[1]
                        qpts = [_to_m(quad.ul), _to_m(quad.ur), _to_m(quad.lr), _to_m(quad.ll)]
                        for i in range(4):
                            a, b = qpts[i], qpts[(i + 1) % 4]
                            raw_segs.append((layer_name, a[0], a[1], b[0], b[1]))

            texts: list[UnderlayText] = []
            text_dict = page.get_text("dict")
            for block in text_dict.get("blocks", []):
                if block.get("type", 0) != 0:
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        txt = str(span.get("text") or "").strip()
                        if not txt:
                            continue
                        origin = span.get("origin") or span.get("bbox", [0, 0])[:2]
                        pos = _to_m(origin)
                        layer_colors.setdefault("PDF_TEXT", "#94a3b8")
                        texts.append(
                            UnderlayText(
                                layer="PDF_TEXT",
                                text=txt,
                                position=pos,
                                height_m=float(span.get("size", 10.0)) * unit_scale,
                                color="#94a3b8",
                            )
                        )
        finally:
            doc.close()

        arr = np.empty((len(raw_segs), 4), dtype=np.float64)
        layer_names: list[str] = []
        for idx, (lnm, x1, y1, x2, y2) in enumerate(raw_segs):
            arr[idx, 0] = x1
            arr[idx, 1] = y1
            arr[idx, 2] = x2
            arr[idx, 3] = y2
            layer_names.append(lnm)

        return UnderlayDocument.from_segments(
            source_path=str(resolved),
            source_format="pdf",
            unit_scale_to_m=unit_scale,
            segments=arr,
            segment_layer_names=layer_names,
            layer_colors=layer_colors,
            texts=texts,
        )


def load_underlay(path: str | Path, **kwargs: object) -> UnderlayDocument:
    """Dispatch to :class:`DxfUnderlayReader` or :class:`PdfUnderlayReader` by suffix."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".dxf":
        return DxfUnderlayReader().read(p, **kwargs)
    if ext == ".pdf":
        return PdfUnderlayReader().read(p, **kwargs)
    raise ValueError(f"Unsupported underlay format '{ext}'. Expected .dxf or .pdf.")


__all__ = [
    "AffineTransform2D",
    "DxfUnderlayReader",
    "PdfUnderlayReader",
    "UnderlayDocument",
    "UnderlayLayerState",
    "UnderlayReader",
    "UnderlaySegment",
    "UnderlayText",
    "load_underlay",
]
