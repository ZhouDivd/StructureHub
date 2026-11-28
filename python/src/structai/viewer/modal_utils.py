"""Modal shape lookup, synthesis, participation factors, and story/case helpers."""

from __future__ import annotations

import math

import numpy as np

from structai.usm import Node, UsmModel
from structai.viewer.state import (
    compute_model_bounds,
    extract_story_elevations,
    resolve_default_case,
)


def _safe_story_elevations(model: UsmModel) -> list[tuple[str, float]]:
    if model.results is not None:
        return extract_story_elevations(model)
    if not model.nodes:
        return []
    zs = sorted(float(n.xyz[2]) for n in model.nodes)
    clusters: list[float] = []
    for z in zs:
        if not clusters or abs(z - clusters[-1]) > 0.05:
            clusters.append(z)
        else:
            clusters[-1] = 0.5 * (clusters[-1] + z)
    if len(clusters) > 1:
        positive = [z for z in clusters if z > clusters[0] + 0.05]
        return [(f"Story{i}", z) for i, z in enumerate(positive, start=1)]
    return [("Level1", clusters[0])]


def _safe_resolve_case(model: UsmModel, requested: str) -> str:
    if model.results is not None:
        return resolve_default_case(model, requested)
    return requested or ""


def _lookup_modal_displacements(
    model: UsmModel,
    modal_index: int,
) -> dict[str, tuple[np.ndarray, np.ndarray]] | None:
    if model.results is None or not model.results.node_displacements:
        return None
    candidates = [
        f"MODE_{modal_index}",
        f"Modal_{modal_index}",
        f"Mode_{modal_index}",
        f"MODAL_{modal_index}",
        f"MODE{modal_index}",
    ]
    lower_map = {k.lower(): k for k in model.results.node_displacements}
    matched_key = None
    for cand in candidates:
        if cand in model.results.node_displacements:
            matched_key = cand
            break
        if cand.lower() in lower_map:
            matched_key = lower_map[cand.lower()]
            break

    if matched_key is None:
        return None

    raw = model.results.node_displacements[matched_key]
    if not raw:
        return None

    vectors: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    peak = 0.0
    for nid, d in raw.items():
        u = np.array([d.u1, d.u2, d.u3], dtype=np.float64)
        r = np.array([d.r1, d.r2, d.r3], dtype=np.float64)
        peak = max(peak, float(np.linalg.norm(u)))
        vectors[nid] = (u, r)

    if peak > 1e-12:
        vectors = {nid: (u / peak, r / peak) for nid, (u, r) in vectors.items()}
    return vectors


def _synthesize_modal_displacements(
    nodes: list[Node],
    bounds: tuple[float, float, float, float, float, float],
    modal_index: int,
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    k = max(1, int(modal_index))
    z_min, z_max = bounds[4], bounds[5]
    height = max(z_max - z_min, 1e-6)
    cx = 0.5 * (bounds[0] + bounds[1])
    cy = 0.5 * (bounds[2] + bounds[3])

    raw_vecs: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    peak = 0.0
    for n in nodes:
        x, y, z = float(n.xyz[0]), float(n.xyz[1]), float(n.xyz[2])
        zn = max(0.0, min(1.0, (z - z_min) / height))
        if k == 1:
            amp = math.sin(0.5 * math.pi * zn)
            slope = (0.5 * math.pi / height) * math.cos(0.5 * math.pi * zn)
            u = np.array([amp, 0.0, 0.0], dtype=np.float64)
            r = np.array([0.0, slope, 0.0], dtype=np.float64)
        elif k == 2:
            amp = math.sin(0.5 * math.pi * zn)
            slope = (0.5 * math.pi / height) * math.cos(0.5 * math.pi * zn)
            u = np.array([0.0, amp, 0.0], dtype=np.float64)
            r = np.array([-slope, 0.0, 0.0], dtype=np.float64)
        elif k == 3:
            dx = x - cx
            dy = y - cy
            u = zn * np.array([-dy, dx, 0.0], dtype=np.float64)
            r = np.array([0.0, 0.0, zn], dtype=np.float64)
        else:
            harmonic = k - 2
            amp = math.sin(harmonic * math.pi * zn)
            slope = (harmonic * math.pi / height) * math.cos(harmonic * math.pi * zn)
            u = np.array([amp, 0.0, 0.0], dtype=np.float64)
            r = np.array([0.0, slope, 0.0], dtype=np.float64)

        peak = max(peak, float(np.linalg.norm(u)))
        raw_vecs[n.id] = (u, r)

    if peak > 1e-12:
        return {nid: (u / peak, r / peak) for nid, (u, r) in raw_vecs.items()}
    return raw_vecs


def compute_modal_factors(model: UsmModel, modal_index: int) -> dict[str, float | int | None]:
    """Return period, frequency, and translation/torsion factors for ``modal_index`` (1-based)."""
    k = max(1, int(modal_index))
    period_s: float | None = None
    freq_hz: float | None = None
    m_rec = None
    if model.results is not None and model.results.modal:
        m_rec = next((m for m in model.results.modal if int(m.mode) == k), None)
        if m_rec is not None:
            period_s = float(m_rec.period_s)
            freq_hz = float(m_rec.frequency_hz)

    m_ux = getattr(m_rec, "ux", None) if m_rec is not None else None
    m_uy = getattr(m_rec, "uy", None) if m_rec is not None else None
    m_uz = getattr(m_rec, "uz", None) if m_rec is not None else None
    m_rz = getattr(m_rec, "rz", None) if m_rec is not None else None
    if m_ux is not None and m_uy is not None and m_rz is not None:
        ux = max(0.0, float(m_ux))
        uy = max(0.0, float(m_uy))
        uz = max(0.0, float(m_uz or 0.0))
        rz = max(0.0, float(m_rz))
        denom = ux + uy + uz + rz
        if denom > 1e-12:
            tx, ty, tz, trz = ux / denom, uy / denom, uz / denom, rz / denom
        else:
            tx = ty = tz = trz = 0.0
        return {
            "mode": k,
            "period_s": period_s,
            "frequency_hz": freq_hz,
            "tx": tx,
            "ty": ty,
            "tz": tz,
            "torsion": trz,
            "translation": tx + ty + tz,
        }

    # Fallback: derive geometric translation/torsion participation from the active mode shape.
    bounds = compute_model_bounds(model)
    modal_vectors = _lookup_modal_displacements(model, k)
    if modal_vectors is None:
        modal_vectors = _synthesize_modal_displacements(model.nodes, bounds, k)

    if not model.nodes:
        return {
            "mode": k,
            "period_s": period_s,
            "frequency_hz": freq_hz,
            "tx": 0.0,
            "ty": 0.0,
            "tz": 0.0,
            "torsion": 0.0,
            "translation": 0.0,
        }

    coords = np.asarray([n.xyz for n in model.nodes], dtype=np.float64)
    zero3 = np.zeros(3, dtype=np.float64)
    disp = np.asarray(
        [modal_vectors.get(n.id, (zero3, zero3))[0] for n in model.nodes],
        dtype=np.float64,
    )
    n_pts = float(len(model.nodes))
    ex = n_pts * float(np.mean(disp[:, 0]) ** 2)
    ey = n_pts * float(np.mean(disp[:, 1]) ** 2)
    ez = n_pts * float(np.mean(disp[:, 2]) ** 2)

    xc = float(np.mean(coords[:, 0]))
    yc = float(np.mean(coords[:, 1]))
    rx = coords[:, 0] - xc
    ry = coords[:, 1] - yc
    r2_sum = float(np.sum(rx * rx + ry * ry))
    if r2_sum > 1e-12:
        theta_z = float(np.sum(-ry * disp[:, 0] + rx * disp[:, 1])) / r2_sum
        et = (theta_z * theta_z) * r2_sum
    else:
        et = 0.0

    denom = ex + ey + ez + et
    if denom > 1e-12:
        tx, ty, tz, trz = ex / denom, ey / denom, ez / denom, et / denom
    else:
        # Pure local / anti-symmetric mode with zero net rigid-body translation & rotation
        e2 = np.sum(disp * disp, axis=0)
        tot = float(np.sum(e2))
        if tot > 1e-12:
            tx, ty, tz, trz = float(e2[0] / tot), float(e2[1] / tot), float(e2[2] / tot), 0.0
        else:
            tx = ty = tz = trz = 0.0

    return {
        "mode": k,
        "period_s": period_s,
        "frequency_hz": freq_hz,
        "tx": tx,
        "ty": ty,
        "tz": tz,
        "torsion": trz,
        "translation": tx + ty + tz,
    }


__all__ = [
    "compute_modal_factors",
]
