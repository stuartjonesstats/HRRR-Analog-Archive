"""US Atlas TopoJSON decoding."""

from pathlib import Path
import json

HISTORY = Path(__file__).resolve().parents[1] / "history"


def _lines():
    data = json.loads((HISTORY / "states-10m.json").read_text())
    sx, sy = data["transform"]["scale"]
    ox, oy = data["transform"]["translate"]
    lines = []
    for arc in data["arcs"]:
        x = y = 0
        line = []
        for dx, dy in arc:
            x += dx
            y += dy
            line.append((round(x * sx + ox, 4), round(y * sy + oy, 4)))
        lines.append(line)
    return lines
