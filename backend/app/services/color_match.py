import math
from typing import Any

from ..schemas import SpoolRecommendation
from .spoolman import extract_rfid_tag, format_spool_display_name, normalize_hex_color


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    norm = normalize_hex_color(hex_color).lstrip("#")
    return (
        int(norm[0:2], 16) / 255.0,
        int(norm[2:4], 16) / 255.0,
        int(norm[4:6], 16) / 255.0,
    )


def _rgb_to_lab(r: float, g: float, b: float) -> tuple[float, float, float]:
    def linearize(c: float) -> float:
        return ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92

    rl, gl, bl = linearize(r), linearize(g), linearize(b)

    # sRGB -> XYZ (D65)
    x = (rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375) / 0.95047
    y = (rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750) / 1.00000
    z = (rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041) / 1.08883

    def f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else (7.787 * t) + (16.0 / 116.0)

    fx, fy, fz = f(x), f(y), f(z)
    L = (116.0 * fy) - 16.0
    a = 500.0 * (fx - fy)
    b_val = 200.0 * (fy - fz)
    return (L, a, b_val)


def color_similarity_percent(hex_a: str, hex_b: str) -> float:
    """Returns 0..100 perceptual similarity based on CIE76 Lab Delta-E."""
    lab_a = _rgb_to_lab(*_hex_to_rgb(hex_a))
    lab_b = _rgb_to_lab(*_hex_to_rgb(hex_b))
    delta_e = math.sqrt(
        (lab_a[0] - lab_b[0]) ** 2
        + (lab_a[1] - lab_b[1]) ** 2
        + (lab_a[2] - lab_b[2]) ** 2
    )
    # Delta-E of 0 -> 100%, Delta-E >= 80 -> 0%
    return round(max(0.0, min(100.0, (1.0 - (delta_e / 80.0)) * 100.0)), 1)


def _normalize_material(material: str) -> str:
    return (material or "").strip().upper().replace("-", "").replace(" ", "")


def rank_spool_recommendations(
    spools: list[dict[str, Any]],
    detected_material: str,
    detected_color: str,
    detected_tray_uuid: str = "",
    detected_sub_brands: str = "",
) -> list[SpoolRecommendation]:
    """Rank Spoolman spools by RFID exact match, material compatibility, and CIE Lab color proximity."""
    norm_target_mat = _normalize_material(detected_material)
    target_uuid = (detected_tray_uuid or "").strip().upper()
    norm_sub = (detected_sub_brands or "").strip().lower()
    results: list[SpoolRecommendation] = []

    for spool in spools:
        if spool.get("archived"):
            continue
        filament = spool.get("filament") or {}
        vendor = (filament.get("vendor") or {}).get("name") or ""
        spool_mat = filament.get("material") or ""
        spool_color = normalize_hex_color(filament.get("color_hex"))
        rfid_tag = extract_rfid_tag(spool)

        color_sim = color_similarity_percent(detected_color, spool_color)
        norm_spool_mat = _normalize_material(spool_mat)

        mat_exact = bool(norm_target_mat and norm_spool_mat and norm_target_mat == norm_spool_mat)
        mat_partial = bool(
            norm_target_mat
            and norm_spool_mat
            and (norm_target_mat in norm_spool_mat or norm_spool_mat in norm_target_mat)
        )

        # Compute weighted ranking score
        if target_uuid and rfid_tag and target_uuid == rfid_tag:
            score = 100.0
            match_label = "Exact RFID Match"
        else:
            score = color_sim * 0.65
            if mat_exact:
                score += 28.0
            elif mat_partial:
                score += 18.0
            if norm_sub and (norm_sub in format_spool_display_name(spool).lower()):
                score += 7.0
            score = round(min(99.5, score), 1)
            if color_sim >= 85.0 and (mat_exact or mat_partial):
                match_label = f"{int(round(color_sim))}% Color Match"
            elif mat_exact or mat_partial:
                match_label = "Material Match"
            elif color_sim >= 75.0:
                match_label = f"{int(round(color_sim))}% Color"
            else:
                match_label = "Inventory Spool"

        initial_weight = float(
            spool.get("initial_weight")
            or filament.get("weight")
            or 1000.0
        )
        remaining_weight = float(
            spool.get("remaining_weight")
            if spool.get("remaining_weight") is not None
            else max(0.0, initial_weight - float(spool.get("used_weight") or 0.0))
        )

        results.append(
            SpoolRecommendation(
                spool_id=int(spool["id"]),
                display_name=format_spool_display_name(spool),
                vendor=vendor,
                material=spool_mat or "Unknown",
                color_hex=spool_color,
                remaining_weight=round(remaining_weight, 1),
                initial_weight=round(initial_weight, 1),
                density=float(filament.get("density") or 1.24),
                diameter=float(filament.get("diameter") or 1.75),
                score=score,
                match_label=match_label,
                rfid_tag=rfid_tag,
            )
        )

    results.sort(key=lambda r: (-r.score, -r.remaining_weight))
    return results
