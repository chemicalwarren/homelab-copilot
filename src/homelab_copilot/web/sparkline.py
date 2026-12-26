"""Inline SVG sparklines from numeric snapshot history."""

from __future__ import annotations


def sparkline_svg(
    values: list[float],
    *,
    width: int = 168,
    height: int = 36,
    label: str = "history",
) -> str:
    if len(values) < 2:
        return ""
    low = min(values)
    high = max(values)
    span = high - low if high != low else 1.0
    pad_x = 1.0
    pad_y = 3.0
    inner_w = width - pad_x * 2
    inner_h = height - pad_y * 2
    last = len(values) - 1
    points: list[str] = []
    for index, value in enumerate(values):
        x = pad_x + (inner_w * index / last)
        y = pad_y + inner_h * (1.0 - ((value - low) / span))
        points.append(f"{x:.1f},{y:.1f}")
    polyline = " ".join(points)
    fill = f"{pad_x:.1f},{height - pad_y:.1f} {polyline} {width - pad_x:.1f},{height - pad_y:.1f}"
    safe_label = (
        label.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )
    return (
        f'<svg class="sparkline" viewBox="0 0 {width} {height}" preserveAspectRatio="none" '
        f'role="img" aria-label="{safe_label}">'
        f'<polygon points="{fill}" fill="currentColor" opacity="0.16"></polygon>'
        f'<polyline points="{polyline}" fill="none" stroke="currentColor" '
        f'stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"></polyline>'
        f"</svg>"
    )
