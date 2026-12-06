"""Fast zero-dependency ASCII PLY 1.0 loader for 3D Previz, Contact Sheets, and PBRT auto-framing.

Supports vertex lists (x y z ...) and polygon faces (triangles, quads, n-gons
fan-triangulated into triangles) with an in-memory mtime cache.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_PLY_CACHE: Dict[Tuple[str, float], Dict[str, Any]] = {}


def load_ascii_ply(path: Path, max_triangles: int = 4000) -> Dict[str, Any]:
    """Parse an ASCII PLY 1.0 file into {positions, indices, bounds, vertex_count, triangle_count}."""
    p = Path(path).resolve()
    mtime = p.stat().st_mtime
    cache_key = (str(p), mtime)
    if cache_key in _PLY_CACHE:
        return _PLY_CACHE[cache_key]

    raw_lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    if not raw_lines or raw_lines[0].strip() != "ply":
        raise ValueError(f"{p.name}: not a PLY file")

    is_ascii = False
    v_count = 0
    f_count = 0
    header_end = -1
    for i, raw in enumerate(raw_lines):
        line = raw.strip()
        if line.startswith("format ascii"):
            is_ascii = True
        elif line.startswith("element vertex "):
            v_count = int(line.split()[2])
        elif line.startswith("element face "):
            f_count = int(line.split()[2])
        elif line == "end_header":
            header_end = i
            break

    if not is_ascii or header_end < 0:
        raise ValueError(f"{p.name}: only ASCII PLY 1.0 is supported for previz loading")

    positions: List[List[float]] = []
    min_v = [float("inf"), float("inf"), float("inf")]
    max_v = [float("-inf"), float("-inf"), float("-inf")]

    v_start = header_end + 1
    for row in raw_lines[v_start : v_start + v_count]:
        parts = row.split()
        if len(parts) < 3:
            continue
        x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
        positions.append([round(x, 5), round(y, 5), round(z, 5)])
        if x < min_v[0]:
            min_v[0] = x
        if y < min_v[1]:
            min_v[1] = y
        if z < min_v[2]:
            min_v[2] = z
        if x > max_v[0]:
            max_v[0] = x
        if y > max_v[1]:
            max_v[1] = y
        if z > max_v[2]:
            max_v[2] = z

    indices: List[int] = []
    f_start = v_start + v_count
    n_pos = len(positions)
    for row in raw_lines[f_start : f_start + f_count]:
        parts = row.split()
        if len(parts) < 4:
            continue
        cnt = int(parts[0])
        verts = [int(tok) for tok in parts[1 : 1 + cnt]]
        if any(vi < 0 or vi >= n_pos for vi in verts):
            continue
        for k in range(1, len(verts) - 1):
            indices.extend([verts[0], verts[k], verts[k + 1]])
            if len(indices) >= max_triangles * 3:
                break
        if len(indices) >= max_triangles * 3:
            break

    bounds: Optional[Dict[str, List[float]]] = None
    if positions:
        bounds = {
            "min": [round(c, 5) for c in min_v],
            "max": [round(c, 5) for c in max_v],
        }

    result = {
        "positions": positions,
        "indices": indices,
        "bounds": bounds,
        "vertex_count": len(positions),
        "triangle_count": len(indices) // 3,
    }
    _PLY_CACHE[cache_key] = result
    return result
