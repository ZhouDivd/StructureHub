"""Shared glTF 2.0 / GLB low-level constants, color, coordinate, and binary helpers."""

from __future__ import annotations

import json
import math
import struct
from typing import Any

import numpy as np

GLB_MAGIC: bytes = b"glTF"
GLB_MAGIC_UINT32: int = 0x46546C67
GLB_VERSION: int = 2
CHUNK_TYPE_JSON: int = 0x4E4F534A  # b"JSON"
CHUNK_TYPE_BIN: int = 0x004E4942  # b"BIN\x00"

GLTF_COMPONENT_FLOAT: int = 5126
GLTF_COMPONENT_USHORT: int = 5123
GLTF_COMPONENT_UINT: int = 5125
GLTF_TARGET_ARRAY_BUFFER: int = 34962
GLTF_TARGET_ELEMENT_ARRAY_BUFFER: int = 34963
GLTF_MODE_TRIANGLES: int = 4
GLTF_MODE_TRIANGLE_STRIP: int = 5
GLTF_MODE_TRIANGLE_FAN: int = 6

GLTF_COMPONENT_DTYPES: dict[int, np.dtype[Any]] = {
    5120: np.dtype("<i1"),
    5121: np.dtype("<u1"),
    5122: np.dtype("<i2"),
    5123: np.dtype("<u2"),
    5125: np.dtype("<u4"),
    5126: np.dtype("<f4"),
}

GLTF_TYPE_COUNTS: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}


def srgb_to_linear_scalar(c: float) -> float:
    """Convert a single sRGB channel in ``[0, 1]`` to linear light."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def srgb_to_linear_array(rgb: np.ndarray) -> np.ndarray:
    """Convert an array of sRGB values in ``[0, 1]`` to linear-light ``float32``."""
    arr = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    linear = np.where(arr <= 0.04045, arr / 12.92, ((arr + 0.055) / 1.055) ** 2.4)
    return linear.astype(np.float32)


def linear_to_srgb_u8(rgb_linear: np.ndarray) -> np.ndarray:
    """Convert linear-light RGB float values in ``[0, 1]`` into 8-bit sRGB ``uint8``."""
    arr = np.clip(np.asarray(rgb_linear, dtype=np.float64), 0.0, 1.0)
    srgb = np.where(
        arr <= 0.0031308,
        arr * 12.92,
        1.055 * np.power(np.maximum(arr, 1e-12), 1.0 / 2.4) - 0.055,
    )
    return np.clip(np.round(srgb * 255.0), 0.0, 255.0).astype(np.uint8)


def hex_to_linear_rgba(hex_color: str, alpha: float = 1.0) -> list[float]:
    """Convert a ``#RRGGBB`` (or ``#RGB``) hex color and alpha to linear RGBA floats."""
    raw = hex_color.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        raw = "cbd5e1"
    r = int(raw[0:2], 16) / 255.0
    g = int(raw[2:4], 16) / 255.0
    b = int(raw[4:6], 16) / 255.0
    a = min(max(float(alpha), 0.0), 1.0)
    return [
        round(srgb_to_linear_scalar(r), 6),
        round(srgb_to_linear_scalar(g), 6),
        round(srgb_to_linear_scalar(b), 6),
        round(a, 6),
    ]


def usm_to_yup_points(
    pts_usm: np.ndarray,
    *,
    dtype: Any = np.float32,
) -> np.ndarray:
    """Convert right-handed Z-up ``(x, y, z)`` coordinates to glTF 2.0 Y-up ``(x, z, -y)``."""
    arr = np.asarray(pts_usm, dtype=dtype)
    out = np.empty_like(arr, dtype=dtype)
    out[..., 0] = arr[..., 0]
    out[..., 1] = arr[..., 2]
    out[..., 2] = -arr[..., 1]
    return out


def usm_point_to_yup(xyz: tuple[float, float, float] | np.ndarray) -> list[float]:
    """Convert a single USM Z-up point ``(x, y, z)`` to glTF Y-up ``[x, z, -y]``."""
    return [float(xyz[0]), float(xyz[2]), float(-xyz[1])]


def yup_to_usm_points(
    pts_yup: np.ndarray,
    *,
    dtype: Any = np.float32,
) -> np.ndarray:
    """Convert glTF 2.0 Y-up ``(x, y, z)`` coordinates to USM Z-up ``(x, -z, y)``."""
    arr = np.asarray(pts_yup, dtype=dtype)
    out = np.empty_like(arr, dtype=dtype)
    out[..., 0] = arr[..., 0]
    out[..., 1] = -arr[..., 2]
    out[..., 2] = arr[..., 1]
    return out


def transform_bounds_usm(
    local_bounds: list[float],
    offset_xyz: tuple[float, float, float],
    rotation_z_deg: float,
    scale: float,
) -> list[float]:
    """Transform a USM AABB ``[xmin, ymin, zmin, xmax, ymax, zmax]`` by scale, Z-yaw, and offset."""
    x0, y0, z0, x1, y1, z1 = [float(v) for v in local_bounds]
    ox, oy, oz = offset_xyz
    rad = math.radians(rotation_z_deg)
    c, s = math.cos(rad), math.sin(rad)
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for lx in (x0, x1):
        for ly in (y0, y1):
            rx = (lx * scale) * c - (ly * scale) * s + ox
            ry = (lx * scale) * s + (ly * scale) * c + oy
            xs.append(rx)
            ys.append(ry)
    for lz in (z0, z1):
        zs.append(lz * scale + oz)
    return [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]


def pad4_bytes(raw: bytes, pad_byte: bytes = b"\x00") -> bytes:
    """Pad ``raw`` to a 4-byte boundary using ``pad_byte``."""
    rem = len(raw) % 4
    if rem == 0:
        return raw
    return raw + (pad_byte * (4 - rem))


def parse_glb_chunks(raw: bytes) -> tuple[dict[str, Any], bytes]:
    """Parse a glTF 2.0 binary ``.glb`` header, JSON chunk, and optional BIN chunk."""
    if len(raw) < 20:
        raise ValueError("Invalid GLB file: data shorter than 20-byte header + chunk prefix.")

    magic, version, total_length = struct.unpack_from("<III", raw, 0)
    if magic != GLB_MAGIC_UINT32:
        raise ValueError(f"Invalid GLB magic header: expected {GLB_MAGIC!r}, got {raw[:4]!r}.")
    if version != GLB_VERSION:
        raise ValueError(f"Unsupported GLB version: expected 2, got {version}.")
    if total_length > len(raw) or total_length < 20:
        raise ValueError(
            f"Invalid GLB length {total_length} for buffer of size {len(raw)} bytes."
        )

    offset = 12
    gltf_json: dict[str, Any] | None = None
    bin_chunk = b""

    while offset + 8 <= total_length:
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        if offset + chunk_len > total_length:
            raise ValueError("Invalid GLB chunk: exceeds declared GLB total length.")
        payload = raw[offset : offset + chunk_len]
        offset += chunk_len

        if chunk_type == CHUNK_TYPE_JSON and gltf_json is None:
            try:
                parsed = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Invalid GLB JSON chunk: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("GLB JSON root must be an object.")
            gltf_json = parsed
        elif chunk_type == CHUNK_TYPE_BIN and not bin_chunk:
            bin_chunk = payload

    if gltf_json is None:
        raise ValueError("Invalid GLB file: missing JSON chunk.")
    return gltf_json, bin_chunk


def pack_glb_bytes(gltf_dict: dict[str, Any], bin_bytes: bytes) -> bytes:
    """Serialize a glTF 2.0 JSON object and optional binary buffer into a ``.glb`` payload."""
    padded_bin = pad4_bytes(bin_bytes, b"\x00")
    json_raw = json.dumps(gltf_dict, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    json_bytes = pad4_bytes(json_raw, b" ")

    has_bin = len(padded_bin) > 0
    total_len = 12 + 8 + len(json_bytes) + ((8 + len(padded_bin)) if has_bin else 0)

    parts = [
        struct.pack("<III", GLB_MAGIC_UINT32, GLB_VERSION, total_len),
        struct.pack("<II", len(json_bytes), CHUNK_TYPE_JSON),
        json_bytes,
    ]
    if has_bin:
        parts.extend(
            [
                struct.pack("<II", len(padded_bin), CHUNK_TYPE_BIN),
                padded_bin,
            ]
        )
    return b"".join(parts)


class GlbAccessorPacker:
    """Incremental builder for glTF 2.0 binary buffer views and VEC3 float accessors."""

    def __init__(self) -> None:
        self._bin_chunks: list[bytes] = []
        self._bin_cursor: int = 0
        self.buffer_views: list[dict[str, Any]] = []
        self.accessors: list[dict[str, Any]] = []

    def append_vec3_float(self, arr: np.ndarray) -> int:
        """Append an ``(N, 3)`` array as a ``VEC3`` ``FLOAT`` accessor and return its index."""
        arr_c = np.ascontiguousarray(arr, dtype="<f4")
        raw = arr_c.tobytes()

        pad = (4 - (self._bin_cursor % 4)) % 4
        if pad:
            self._bin_chunks.append(b"\x00" * pad)
            self._bin_cursor += pad

        bv_idx = len(self.buffer_views)
        self.buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": self._bin_cursor,
                "byteLength": len(raw),
                "target": GLTF_TARGET_ARRAY_BUFFER,
            }
        )
        self._bin_chunks.append(raw)
        self._bin_cursor += len(raw)

        mins = [float(v) for v in np.min(arr_c, axis=0)]
        maxs = [float(v) for v in np.max(arr_c, axis=0)]
        acc_idx = len(self.accessors)
        self.accessors.append(
            {
                "bufferView": bv_idx,
                "byteOffset": 0,
                "componentType": GLTF_COMPONENT_FLOAT,
                "count": int(arr_c.shape[0]),
                "type": "VEC3",
                "min": mins,
                "max": maxs,
            }
        )
        return acc_idx

    def finish_bin(self) -> bytes:
        """Return the 4-byte-aligned binary buffer payload."""
        return pad4_bytes(b"".join(self._bin_chunks), b"\x00")


__all__ = [
    "CHUNK_TYPE_BIN",
    "CHUNK_TYPE_JSON",
    "GLB_MAGIC",
    "GLB_MAGIC_UINT32",
    "GLB_VERSION",
    "GLTF_COMPONENT_DTYPES",
    "GLTF_COMPONENT_FLOAT",
    "GLTF_COMPONENT_UINT",
    "GLTF_COMPONENT_USHORT",
    "GLTF_MODE_TRIANGLES",
    "GLTF_MODE_TRIANGLE_FAN",
    "GLTF_MODE_TRIANGLE_STRIP",
    "GLTF_TARGET_ARRAY_BUFFER",
    "GLTF_TARGET_ELEMENT_ARRAY_BUFFER",
    "GLTF_TYPE_COUNTS",
    "GlbAccessorPacker",
    "hex_to_linear_rgba",
    "linear_to_srgb_u8",
    "pack_glb_bytes",
    "pad4_bytes",
    "parse_glb_chunks",
    "srgb_to_linear_array",
    "srgb_to_linear_scalar",
    "transform_bounds_usm",
    "usm_point_to_yup",
    "usm_to_yup_points",
    "yup_to_usm_points",
]
