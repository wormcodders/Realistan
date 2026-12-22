import os
import re
import math
import uuid
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from app.core.config import settings
from app.core.dialogue_processor import (
    clean_dialogue_display_text,
    parse_sequential_dialogue_turns,
)
from app.core.text_shaper import ShapedTextRenderer
from app.services.media_storage import MediaStorageService

logger = logging.getLogger("BubbleRenderer")

def get_font(size: int, bold: bool = False, italic: bool = False) -> ImageFont.ImageFont:
    """
    Loads a Unicode/Devanagari + Latin capable TrueType font cleanly across Windows/Linux.
    Prioritizes Nirmala UI (Windows) which natively supports both English and Hindi/Devanagari
    with matching metrics in Pillow, libass (FFmpeg), and Chromium Edit Mode.
    """
    if bold and italic:
        candidates = [
            ("C:/Windows/Fonts/Nirmala.ttc", 1),
            ("C:/Windows/Fonts/segoeuiz.ttf", 0),
            ("C:/Windows/Fonts/arialbi.ttf", 0),
            ("C:/Windows/Fonts/calibriz.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf", 0),
        ]
    elif bold:
        candidates = [
            ("C:/Windows/Fonts/Nirmala.ttc", 1),
            ("C:/Windows/Fonts/segoeuib.ttf", 0),
            ("C:/Windows/Fonts/arialbd.ttf", 0),
            ("C:/Windows/Fonts/calibrib.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
        ]
    elif italic:
        candidates = [
            ("C:/Windows/Fonts/Nirmala.ttc", 0),
            ("C:/Windows/Fonts/segoeuii.ttf", 0),
            ("C:/Windows/Fonts/ariali.ttf", 0),
            ("C:/Windows/Fonts/calibrii.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf", 0),
        ]
    else:
        candidates = [
            ("C:/Windows/Fonts/Nirmala.ttc", 0),
            ("C:/Windows/Fonts/segoeui.ttf", 0),
            ("C:/Windows/Fonts/arial.ttf", 0),
            ("C:/Windows/Fonts/calibri.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
        ]
    for path, idx in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size, index=idx)
            except Exception:
                pass
    return ImageFont.load_default()

def wrap_text(text: str, font: ImageFont.ImageFont, max_width: int, draw: ImageDraw.ImageDraw, font_size: Optional[int] = None) -> List[str]:
    """Wraps text using HarfBuzz-shaped pixel widths so no line exceeds max_width."""
    words = text.split()
    lines = []
    current_line = []
    eff_size = int(font_size or getattr(font, "size", 56) or 56)

    for word in words:
        test_line = " ".join(current_line + [word])
        w, _ = ShapedTextRenderer.measure_text(test_line, eff_size, bold=True)
        if w <= max_width:
            current_line.append(word)
        else:
            if current_line:
                lines.append(" ".join(current_line))
                current_line = [word]
            else:
                lines.append(word)
    if current_line:
        lines.append(" ".join(current_line))
    return lines

def draw_dashed_rounded_rect(draw: ImageDraw.ImageDraw, box: List[int], radius: int, color: Any, width: int = 3, dash_len: int = 14, gap_len: int = 8):
    """Draws a clean, antialiased dashed rounded rectangle outline matching modern web UI."""
    x1, y1, x2, y2 = box
    r = max(2, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    pts = []
    
    # Top edge
    for x in range(int(x1 + r), int(x2 - r), 2):
        pts.append((x, y1))
    # Top-right arc
    steps = 14
    for i in range(steps + 1):
        angle = -math.pi / 2 + (math.pi / 2) * (i / steps)
        pts.append((x2 - r + r * math.cos(angle), y1 + r + r * math.sin(angle)))
    # Right edge
    for y in range(int(y1 + r), int(y2 - r), 2):
        pts.append((x2, y))
    # Bottom-right arc
    for i in range(steps + 1):
        angle = 0 + (math.pi / 2) * (i / steps)
        pts.append((x2 - r + r * math.cos(angle), y2 - r + r * math.sin(angle)))
    # Bottom edge
    for x in range(int(x2 - r), int(x1 + r), -2):
        pts.append((x, y2))
    # Bottom-left arc
    for i in range(steps + 1):
        angle = math.pi / 2 + (math.pi / 2) * (i / steps)
        pts.append((x1 + r + r * math.cos(angle), y2 - r + r * math.sin(angle)))
    # Left edge
    for y in range(int(y2 - r), int(y1 + r), -2):
        pts.append((x1, y))
    # Top-left arc
    for i in range(steps + 1):
        angle = math.pi + (math.pi / 2) * (i / steps)
        pts.append((x1 + r + r * math.cos(angle), y1 + r + r * math.sin(angle)))

    total_pts = len(pts)
    drawing_dash = True
    cur_dash_dist = 0.0
    dash_pts = []
    
    for i in range(total_pts):
        p1 = pts[i]
        p2 = pts[(i + 1) % total_pts]
        d = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if drawing_dash:
            dash_pts.append(p1)
            cur_dash_dist += d
            if cur_dash_dist >= dash_len:
                dash_pts.append(p2)
                if len(dash_pts) >= 2:
                    draw.line(dash_pts, fill=color, width=width)
                dash_pts = []
                drawing_dash = False
                cur_dash_dist = 0.0
        else:
            cur_dash_dist += d
            if cur_dash_dist >= gap_len:
                drawing_dash = True
                cur_dash_dist = 0.0
                dash_pts = [p2]
                
    if drawing_dash and len(dash_pts) >= 2:
        draw.line(dash_pts, fill=color, width=width)

def compute_cloud_puffs(w: float, h: float, scale: float = 1.0):
    """
    Computes a fluffy, evenly scalloped ring of perimeter cloud puffs for any (w, h) content box.
    Shared identically between Python Pillow rendering and Frontend SVG Edit Mode.
    Returns (r_base, puffs_list_of_cx_cy_r).
    """
    w = max(60.0, float(w))
    h = max(40.0, float(h))
    r_base = max(28.0 * scale, min(46.0 * scale, min(w, h) * 0.36))

    puffs = []
    # Top & bottom edges: spaced generously so every puff reads as a plush comic lobe
    n_x = max(4, round((w - r_base * 0.5) / (r_base * 1.55)))
    span_x = max(1.0, w - r_base * 0.6)
    start_x = r_base * 0.30
    for i in range(n_x + 1):
        cx = start_x + (span_x * i / n_x)
        var_top = 1.14 if (i % 2 == 1) else 0.96
        var_bot = 1.14 if (i % 2 == 0) else 0.96
        puffs.append((cx, r_base * 0.14, r_base * var_top))
        puffs.append((cx, h - r_base * 0.14, r_base * var_bot))

    # Left & right curved end caps
    n_y = max(2, round(h / (r_base * 1.35)))
    span_y = max(1.0, h - r_base * 0.7)
    start_y = r_base * 0.35
    for j in range(n_y + 1):
        cy = start_y + (span_y * j / n_y)
        var_side = 1.06 if (j % 2 == 1) else 0.94
        puffs.append((r_base * 0.12, cy, r_base * var_side))
        puffs.append((w - r_base * 0.12, cy, r_base * var_side))

    return r_base, puffs


def draw_thought_cloud(overlay: Image.Image, draw: ImageDraw.ImageDraw, box: List[int], palette: Dict[str, Any], scale: float = 1.0) -> float:
    """
    Renders a smooth, fluffy, anti-aliased multi-puffed comic thought cloud via 2x supersampled
    two-pass silhouette union (black ink outline pass -> white interior pass).
    Zero interior mesh lines, zero square MaxFilter roughness, and 100% identical to Edit Mode SVG.
    Returns outer puff margin in pixels for clean thought-trail anchoring.
    """
    x1, y1, x2, y2 = box
    w = max(60, x2 - x1)
    h = max(40, y2 - y1)
    border_w = max(3, int(round(4.5 * scale)))
    s_off = max(2, int(round(5 * scale)))

    r_base, puffs = compute_cloud_puffs(w, h, scale=scale)
    max_puff_r = max((r for _, _, r in puffs), default=r_base)
    pad = int(math.ceil(max_puff_r * 1.35)) + border_w + s_off + 6

    ss = 2  # 2x supersampling for silky anti-aliased comic ink curves
    crop_w = w + pad * 2
    crop_h = h + pad * 2

    # 1. Soft drop shadow (single silhouette alpha paste so overlapping circles don't compound)
    shadow_l = Image.new("L", (crop_w * ss, crop_h * ss), 0)
    s_draw = ImageDraw.Draw(shadow_l)
    ox = (pad + s_off) * ss
    oy = (pad + s_off) * ss
    bw_ss = border_w * ss
    s_draw.rounded_rectangle(
        [ox - bw_ss, oy - bw_ss, ox + w * ss + bw_ss, oy + h * ss + bw_ss],
        radius=int(18 * scale * ss),
        fill=255,
    )
    for cx, cy, r in puffs:
        px = ox + cx * ss
        py = oy + cy * ss
        pr = r * ss + bw_ss
        s_draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=255)
    shadow_small = shadow_l.resize((crop_w, crop_h), Image.Resampling.LANCZOS)
    shadow_rgba = Image.new("RGBA", (crop_w, crop_h), (0, 0, 0, 95))
    shadow_masked = Image.new("RGBA", (crop_w, crop_h), (0, 0, 0, 0))
    shadow_masked.paste(shadow_rgba, (0, 0), shadow_small)

    # 2. Two-pass crisp ink + pure white fill at 2x resolution
    cloud_ss = Image.new("RGBA", (crop_w * ss, crop_h * ss), (0, 0, 0, 0))
    c_draw = ImageDraw.Draw(cloud_ss)
    bx = pad * ss
    by = pad * ss
    border_col = tuple(palette.get("border", (0, 0, 0, 255)))
    bg_col = tuple(palette.get("bg", (255, 255, 255, 255)))

    # Pass 1: Unified black outline silhouette
    c_draw.rounded_rectangle(
        [bx - bw_ss, by - bw_ss, bx + w * ss + bw_ss, by + h * ss + bw_ss],
        radius=int(18 * scale * ss),
        fill=border_col,
    )
    for cx, cy, r in puffs:
        px = bx + cx * ss
        py = by + cy * ss
        pr = r * ss + bw_ss
        c_draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=border_col)

    # Pass 2: Unified white body fill (erases all internal overlaps seamlessly)
    c_draw.rounded_rectangle(
        [bx, by, bx + w * ss, by + h * ss],
        radius=int(14 * scale * ss),
        fill=bg_col,
    )
    for cx, cy, r in puffs:
        px = bx + cx * ss
        py = by + cy * ss
        pr = r * ss
        c_draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=bg_col)

    cloud_aa = cloud_ss.resize((crop_w, crop_h), Image.Resampling.LANCZOS)

    paste_x = x1 - pad
    paste_y = y1 - pad
    # Safely crop/paste inside overlay bounds
    tmp_layer = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    tmp_layer.paste(shadow_masked, (paste_x, paste_y))
    overlay.alpha_composite(tmp_layer)
    tmp_cloud = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    tmp_cloud.paste(cloud_aa, (paste_x, paste_y))
    overlay.alpha_composite(tmp_cloud)

    return float(r_base * 1.10)

def draw_thought_trail(draw: ImageDraw.ImageDraw, tx: int, ty: int, tail_dir: str, palette: Dict[str, Any], scale: float = 1.0):
    """
    Renders 3 clearly visible, well-separated comic circular thought-trail bubbles leading toward the character.
    """
    bg = palette["bg"]
    border = palette["border"]
    border_w = max(3, int(3.8 * scale))

    c_specs = [
        (int(17 * scale), int(24 * scale)),
        (int(12 * scale), int(60 * scale)),
        (int(7 * scale), int(90 * scale)),
    ]

    s_off = int(4 * scale)
    for r, dist in c_specs:
        if tail_dir == "bottom-right":
            cx = tx + int(dist * 0.45)
            cy = ty + dist
        elif tail_dir == "bottom-left":
            cx = tx - int(dist * 0.45)
            cy = ty + dist
        elif tail_dir == "bottom-center":
            cx = tx + int(dist * 0.12)
            cy = ty + dist
        elif tail_dir == "top-right":
            cx = tx + int(dist * 0.45)
            cy = ty - dist
        elif tail_dir == "top-left":
            cx = tx - int(dist * 0.45)
            cy = ty - dist
        elif tail_dir == "top-center":
            cx = tx + int(dist * 0.12)
            cy = ty - dist
        elif tail_dir == "left":
            cx = tx - dist
            cy = ty + int(dist * 0.2)
        elif tail_dir == "right":
            cx = tx + dist
            cy = ty + int(dist * 0.2)
        else:
            cx = tx + int(dist * 0.45)
            cy = ty + dist

        draw.ellipse([cx - r + s_off, cy - r + s_off, cx + r + s_off, cy + r + s_off], fill=(0, 0, 0, 100))
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg, outline=border, width=border_w)

class BubbleRenderer:
    # Classic print-comic palette: pure white fill, crisp black ink border, sharp black text
    _COMIC_PALETTE = {
        "bg": (255, 255, 255, 250),
        "border": (0, 0, 0, 255),
        "text": (0, 0, 0, 255),
        "accent": (0, 0, 0),
    }
    SPEAKER_PALETTES = [
        dict(_COMIC_PALETTE),
        dict(_COMIC_PALETTE),
        dict(_COMIC_PALETTE),
        dict(_COMIC_PALETTE),
    ]

    @staticmethod
    def _measure_wrapped_lines(
        wrapped: List[str],
        font: ImageFont.ImageFont,
        draw: ImageDraw.ImageDraw,
        line_spacing: int,
        font_size: Optional[int] = None,
    ):
        eff_size = int(font_size or getattr(font, "size", 56) or 56)
        _, _, metric_h = ShapedTextRenderer.get_line_metrics(eff_size, bold=True)
        max_line_w = 0
        line_heights: List[int] = []
        for line in wrapped:
            line_w, measured_h = ShapedTextRenderer.measure_text(line, eff_size, bold=True)
            line_h = max(metric_h, measured_h)
            max_line_w = max(max_line_w, line_w)
            line_heights.append(line_h)
        total_h = sum(line_heights) + line_spacing * max(0, len(wrapped) - 1)
        return max_line_w, total_h, line_heights

    @staticmethod
    def _get_speech_tail_points(
        box_x: int,
        box_y: int,
        bubble_w: int,
        bubble_h: int,
        corner_r: int,
        tail_dir: str,
        border_w: int,
        scale: float,
    ):
        """Computes outer ink points and interior throat points for a bold comic speech pointer."""
        tw = min(int(50 * scale), max(int(28 * scale), bubble_w // 4))
        th = int(76 * scale)
        inset = max(4, border_w + 3)
        edge_y_bot = box_y + bubble_h - max(1, border_w // 2)
        edge_y_top = box_y + max(1, border_w // 2)
        edge_x_left = box_x + max(1, border_w // 2)
        edge_x_right = box_x + bubble_w - max(1, border_w // 2)
        side_offset = min(int(48 * scale), max(corner_r + 6, bubble_w // 6))

        if tail_dir == "bottom-left":
            ax1 = box_x + side_offset
            ax2 = min(box_x + bubble_w - corner_r, ax1 + tw)
            p1, p2 = (ax1, edge_y_bot), (ax2, edge_y_bot)
            tip = (ax1 - int(tw * 0.45), box_y + bubble_h + th)
            throat = [(ax1 + 1, edge_y_bot - inset), (ax2 - 1, edge_y_bot - inset)]
        elif tail_dir == "bottom-right":
            ax2 = box_x + bubble_w - side_offset
            ax1 = max(box_x + corner_r, ax2 - tw)
            p1, p2 = (ax1, edge_y_bot), (ax2, edge_y_bot)
            tip = (ax2 + int(tw * 0.45), box_y + bubble_h + th)
            throat = [(ax1 + 1, edge_y_bot - inset), (ax2 - 1, edge_y_bot - inset)]
        elif tail_dir == "bottom-center":
            ax1 = box_x + (bubble_w // 2) - (tw // 2)
            ax2 = ax1 + tw
            p1, p2 = (ax1, edge_y_bot), (ax2, edge_y_bot)
            tip = (ax1 + int(tw * 0.25), box_y + bubble_h + th)
            throat = [(ax1 + 1, edge_y_bot - inset), (ax2 - 1, edge_y_bot - inset)]
        elif tail_dir == "top-left":
            ax1 = box_x + side_offset
            ax2 = min(box_x + bubble_w - corner_r, ax1 + tw)
            p1, p2 = (ax1, edge_y_top), (ax2, edge_y_top)
            tip = (ax1 - int(tw * 0.45), box_y - th)
            throat = [(ax1 + 1, edge_y_top + inset), (ax2 - 1, edge_y_top + inset)]
        elif tail_dir == "top-right":
            ax2 = box_x + bubble_w - side_offset
            ax1 = max(box_x + corner_r, ax2 - tw)
            p1, p2 = (ax1, edge_y_top), (ax2, edge_y_top)
            tip = (ax2 + int(tw * 0.45), box_y - th)
            throat = [(ax1 + 1, edge_y_top + inset), (ax2 - 1, edge_y_top + inset)]
        elif tail_dir == "top-center":
            ax1 = box_x + (bubble_w // 2) - (tw // 2)
            ax2 = ax1 + tw
            p1, p2 = (ax1, edge_y_top), (ax2, edge_y_top)
            tip = (ax1 + int(tw * 0.25), box_y - th)
            throat = [(ax1 + 1, edge_y_top + inset), (ax2 - 1, edge_y_top + inset)]
        elif tail_dir == "left":
            vy = min(int(44 * scale), max(corner_r + 6, bubble_h // 4))
            ay1 = box_y + (bubble_h // 2) - (vy // 2)
            ay2 = ay1 + vy
            p1, p2 = (edge_x_left, ay1), (edge_x_left, ay2)
            tip = (box_x - th, ay2 + int(vy * 0.35))
            throat = [(edge_x_left + inset, ay1 + 1), (edge_x_left + inset, ay2 - 1)]
        elif tail_dir == "right":
            vy = min(int(44 * scale), max(corner_r + 6, bubble_h // 4))
            ay1 = box_y + (bubble_h // 2) - (vy // 2)
            ay2 = ay1 + vy
            p1, p2 = (edge_x_right, ay1), (edge_x_right, ay2)
            tip = (box_x + bubble_w + th, ay2 + int(vy * 0.35))
            throat = [(edge_x_right - inset, ay1 + 1), (edge_x_right - inset, ay2 - 1)]
        else:
            ax1 = box_x + side_offset
            ax2 = min(box_x + bubble_w - corner_r, ax1 + tw)
            p1, p2 = (ax1, edge_y_bot), (ax2, edge_y_bot)
            tip = (ax1 - int(tw * 0.45), box_y + bubble_h + th)
            throat = [(ax1 + 1, edge_y_bot - inset), (ax2 - 1, edge_y_bot - inset)]

        fill_poly = [throat[0], p1, tip, p2, throat[1]]
        outline_pts = [p1, tip, p2]
        shadow_poly = [p1, tip, p2]
        return fill_poly, outline_pts, shadow_poly

    @staticmethod
    def compute_speaker_focus_point(layout: Optional[Dict[str, Any]]) -> tuple[float, float]:
        """Estimates normalized (fx, fy) character focus coordinates from a bubble's box and tail direction."""
        if not layout:
            return 0.5, 0.42
        cw = float(layout.get("canvas_width") or 1080.0)
        ch = float(layout.get("canvas_height") or 1920.0)
        bx = float(layout.get("box_x") or 0.0)
        by = float(layout.get("box_y") or 0.0)
        bw = float(layout.get("bubble_w") or 200.0)
        bh = float(layout.get("bubble_h") or 100.0)
        tail_dir = str(layout.get("tail_dir") or "bottom-center").lower()

        cx = (bx + bw * 0.5) / cw
        cy = (by + bh * 0.5) / ch
        left_x = (bx + min(64.0, bw * 0.25)) / cw
        right_x = (bx + bw - min(64.0, bw * 0.25)) / cw
        top_y = (by / ch) - 0.16
        bot_y = ((by + bh) / ch) + 0.16

        if tail_dir == "bottom-left":
            fx, fy = left_x, bot_y
        elif tail_dir == "bottom-right":
            fx, fy = right_x, bot_y
        elif tail_dir == "bottom-center":
            fx, fy = cx, bot_y
        elif tail_dir == "top-left":
            fx, fy = left_x, top_y
        elif tail_dir == "top-right":
            fx, fy = right_x, top_y
        elif tail_dir == "top-center":
            fx, fy = cx, top_y
        elif tail_dir == "left":
            fx, fy = (bx / cw) - 0.16, cy
        elif tail_dir == "right":
            fx, fy = ((bx + bw) / cw) + 0.16, cy
        else:
            fx, fy = cx, bot_y

        return (
            round(max(0.12, min(0.88, fx)), 3),
            round(max(0.18, min(0.82, fy)), 3),
        )

    @classmethod
    def clean_speech_bubble_text(cls, text: str) -> str:
        """
        Strips all bracketed emotion tags, vocal direction, and markup from written dialogue
        so only clean spoken dialogue or thoughts appear inside clouds/bubbles.
        """
        return clean_dialogue_display_text(text)

    @classmethod
    def _build_bubble_data(
        cls,
        dialogue: str,
        characters: Optional[List[Any]] = None,
    ) -> List[Dict[str, Any]]:
        turns = parse_sequential_dialogue_turns(
            dialogue=dialogue,
            characters=characters,
            include_narration=False,
        )
        bubble_data: List[Dict[str, Any]] = []
        for t in turns:
            slot = int(t["slot"])
            palette = cls.SPEAKER_PALETTES[slot % len(cls.SPEAKER_PALETTES)]
            bubble_data.append({
                "turn_index": int(t["turn_index"]),
                "slot": slot,
                "text": t["clean_text"],
                "palette": palette,
                "is_thought_default": t["bubble_type"] == "thought",
            })
        return bubble_data

    @staticmethod
    def _build_position_lookups(
        positions: Optional[List[Dict[str, Any]]],
        bubble_data: List[Dict[str, Any]],
    ):
        pos_by_idx: Dict[int, Dict[str, Any]] = {}
        anchor_by_slot: Dict[int, Dict[str, Any]] = {}
        if not positions:
            return pos_by_idx, anchor_by_slot

        for idx, p in enumerate(positions):
            if not isinstance(p, dict):
                continue
            sp_slot = p.get("speaker_slot")
            slot_val = p.get("slot")
            if sp_slot is not None:
                anchor_by_slot.setdefault(int(sp_slot), p)
            elif slot_val is not None:
                anchor_by_slot.setdefault(int(slot_val), p)

            if p.get("bubble_idx") is not None:
                pos_by_idx[int(p["bubble_idx"])] = p
            elif len(positions) == len(bubble_data):
                pos_by_idx[idx] = p
            elif slot_val is not None:
                pos_by_idx.setdefault(int(slot_val), p)
            else:
                pos_by_idx[idx] = p

        return pos_by_idx, anchor_by_slot

    @classmethod
    def _draw_single_bubble_on_overlay(
        cls,
        overlay: Image.Image,
        draw: ImageDraw.ImageDraw,
        width: int,
        height: int,
        b: Dict[str, Any],
        b_idx: int,
        bubble_data: List[Dict[str, Any]],
        pos_by_idx: Dict[int, Dict[str, Any]],
        anchor_by_slot: Dict[int, Dict[str, Any]],
        prev_bottom: int,
        swap_positions: bool,
        single_turn_mode: bool,
        draw_text: bool,
    ) -> tuple[Dict[str, Any], int]:
        scale = width / 1080.0
        default_font_size = max(24, int(56 * scale))
        line_spacing = int(10 * scale)
        tail_clearance = int(84 * scale)
        num_bubbles = len(bubble_data)
        slot = int(b["slot"])

        explicit_turn_pos = pos_by_idx.get(b_idx)
        if explicit_turn_pos is not None:
            exp_sp = explicit_turn_pos.get("speaker_slot")
            if exp_sp is None and explicit_turn_pos.get("bubble_idx") is None:
                exp_sp = explicit_turn_pos.get("slot")
            if exp_sp is not None and int(exp_sp) != slot:
                explicit_turn_pos = None
        slot_anchor = anchor_by_slot.get(slot)
        if not single_turn_mode and explicit_turn_pos is None:
            same_slot_bubbles = [x for x in bubble_data if x.get("slot") == slot]
            if len(same_slot_bubbles) == 1 and slot in pos_by_idx:
                candidate_pos = pos_by_idx[slot]
                cand_sp = candidate_pos.get("speaker_slot")
                if cand_sp is None or int(cand_sp) == slot:
                    explicit_turn_pos = candidate_pos

        if single_turn_mode:
            geom_pos = explicit_turn_pos or slot_anchor
            inherited_from_slot = (explicit_turn_pos is None and slot_anchor is not None)
        else:
            geom_pos = explicit_turn_pos
            inherited_from_slot = False

        # Bubble type: preserve explicit per-turn toggle if specified; otherwise follow turn's [thought] tag
        if explicit_turn_pos and explicit_turn_pos.get("bubble_type"):
            bubble_type = explicit_turn_pos["bubble_type"]
        elif (
            not single_turn_mode
            and geom_pos
            and geom_pos.get("bubble_type")
        ):
            bubble_type = geom_pos["bubble_type"]
        else:
            same_slot_count = sum(1 for x in bubble_data if x.get("slot") == slot)
            if same_slot_count == 1 and geom_pos and geom_pos.get("bubble_type"):
                bubble_type = geom_pos["bubble_type"]
            else:
                bubble_type = "thought" if b["is_thought_default"] else "speech"

        if geom_pos and geom_pos.get("font_size"):
            b_font_size = max(24, int(float(geom_pos["font_size"]) * scale))
        else:
            b_font_size = default_font_size

        padding_x = int(28 * scale * (b_font_size / 56.0))
        padding_y = int(20 * scale * (b_font_size / 56.0))

        # Use w_pct only on explicit same-turn custom width (never stretch a longer sequential turn to another turn's width)
        target_bubble_w = 0
        if explicit_turn_pos and not inherited_from_slot and explicit_turn_pos.get("w_pct"):
            target_bubble_w = int(width * float(explicit_turn_pos["w_pct"]))
            max_text_w = max(
                int(width * 0.20),
                min(int(width * 0.84) - (padding_x * 2), int((target_bubble_w - (padding_x * 2)) * 1.10)),
            )
        else:
            max_text_w = int(width * 0.72) - (padding_x * 2)

        while b_font_size > int(34 * scale):
            b_font = get_font(b_font_size, bold=True, italic=False)
            padding_x = int(28 * scale * (b_font_size / 56.0))
            padding_y = int(20 * scale * (b_font_size / 56.0))
            if target_bubble_w:
                max_text_w = max(
                    int(width * 0.20),
                    min(int(width * 0.84) - (padding_x * 2), int((target_bubble_w - (padding_x * 2)) * 1.10)),
                )
            else:
                max_text_w = int(width * 0.72) - (padding_x * 2)
            wrapped = wrap_text(b["text"], b_font, max_text_w, draw, font_size=b_font_size)
            _, test_text_h, _ = cls._measure_wrapped_lines(wrapped, b_font, draw, line_spacing, font_size=b_font_size)
            if test_text_h + (padding_y * 2) <= int(height * 0.42):
                break
            b_font_size -= int(4 * scale)

        b_font = get_font(b_font_size, bold=True, italic=False)
        wrapped = wrap_text(b["text"], b_font, max_text_w, draw, font_size=b_font_size)
        max_line_w, text_h, line_heights = cls._measure_wrapped_lines(wrapped, b_font, draw, line_spacing, font_size=b_font_size)

        bubble_w = max(max_line_w + (padding_x * 2), target_bubble_w)
        bubble_h = text_h + (padding_y * 2) + int(4 * scale)
        if explicit_turn_pos and not inherited_from_slot and explicit_turn_pos.get("h_pct"):
            bubble_h = max(bubble_h, int(height * float(explicit_turn_pos["h_pct"])))

        if geom_pos and "x_pct" in geom_pos and "y_pct" in geom_pos:
            box_x = int(width * float(geom_pos["x_pct"]))
            box_y = int(height * float(geom_pos["y_pct"]))
            box_x = max(int(width * 0.01), min(width - bubble_w - int(width * 0.01), box_x))
            box_y = max(int(height * 0.01), min(height - bubble_h - int(height * 0.01), box_y))
            tail_dir = geom_pos.get("tail_dir") or (
                "bottom-left" if (box_x + bubble_w / 2) < (width * 0.5) else "bottom-right"
            )
        elif single_turn_mode:
            # Assign stable per-character default anchors based on distinct speaker slots in scene
            ordered_slots: List[int] = []
            for item in bubble_data:
                s_val = int(item["slot"])
                if s_val not in ordered_slots:
                    ordered_slots.append(s_val)
            slot_rank = ordered_slots.index(slot) if slot in ordered_slots else 0
            num_unique = len(ordered_slots)

            if num_unique <= 1:
                box_x = (width - bubble_w) // 2
                box_y = int(height * 0.08)
                tail_dir = "bottom-center"
            elif num_unique == 2:
                eff_rank = (1 - slot_rank) if swap_positions else slot_rank
                if eff_rank == 0:
                    box_x = max(int(width * 0.06), width - bubble_w - int(width * 0.06))
                    box_y = int(height * 0.07)
                    tail_dir = "bottom-right"
                else:
                    box_x = int(width * 0.06)
                    box_y = int(height * 0.36)
                    tail_dir = "bottom-left"
            else:
                eff_rank = slot_rank if not swap_positions else (num_unique - 1 - slot_rank)
                is_left = (eff_rank % 2 == 1)
                step_y = (height * 0.50) / max(1, num_unique)
                box_x = (
                    int(width * 0.06)
                    if is_left
                    else max(int(width * 0.06), width - bubble_w - int(width * 0.06))
                )
                box_y = min(
                    int(height * 0.06 + (eff_rank * step_y)),
                    height - bubble_h - tail_clearance - int(height * 0.02),
                )
                tail_dir = "bottom-left" if is_left else "bottom-right"
        else:
            if num_bubbles == 1:
                box_x = (width - bubble_w) // 2
                box_y = int(height * 0.08)
                tail_dir = "bottom-center"
            elif num_bubbles == 2:
                effective_idx = (1 - b_idx) if swap_positions else b_idx
                if effective_idx == 0:
                    box_x = max(int(width * 0.06), width - bubble_w - int(width * 0.06))
                    box_y = int(height * 0.06)
                    tail_dir = "bottom-right"
                else:
                    box_x = int(width * 0.06)
                    intended_y = int(height * 0.58) - bubble_h
                    box_y = max(intended_y, prev_bottom + tail_clearance) if prev_bottom > 0 else intended_y
                    box_y = min(box_y, height - bubble_h - tail_clearance - int(height * 0.02))
                    tail_dir = "bottom-left"
            else:
                step_y = (height * 0.56) / num_bubbles
                is_left = (b_idx % 2 == 0) if not swap_positions else (b_idx % 2 != 0)
                box_x = int(width * 0.06) if is_left else max(int(width * 0.06), width - bubble_w - int(width * 0.06))
                intended_y = int(height * 0.05 + (b_idx * step_y))
                box_y = max(intended_y, prev_bottom + tail_clearance) if prev_bottom > 0 else intended_y
                box_y = min(box_y, height - bubble_h - tail_clearance - int(height * 0.02))
                tail_dir = "bottom-left" if is_left else "bottom-right"

        new_prev_bottom = max(prev_bottom, box_y + bubble_h)

        r = int(24 * scale)
        box_coords = [box_x, box_y, box_x + bubble_w, box_y + bubble_h]
        border_w = max(3, int(4.5 * scale))
        shadow_offset = int(5 * scale)

        if bubble_type == "thought":
            cm = int(draw_thought_cloud(overlay, draw, box_coords, b["palette"], scale=scale))
            anchor_x_off = min(int(50 * scale), max(int(24 * scale), bubble_w // 4))
            if tail_dir == "bottom-left":
                tx, ty = box_x + anchor_x_off, box_y + bubble_h + cm
            elif tail_dir == "bottom-right":
                tx, ty = box_x + bubble_w - anchor_x_off, box_y + bubble_h + cm
            elif tail_dir == "bottom-center":
                tx, ty = box_x + (bubble_w // 2), box_y + bubble_h + cm
            elif tail_dir == "top-left":
                tx, ty = box_x + anchor_x_off, box_y - cm
            elif tail_dir == "top-right":
                tx, ty = box_x + bubble_w - anchor_x_off, box_y - cm
            elif tail_dir == "top-center":
                tx, ty = box_x + (bubble_w // 2), box_y - cm
            elif tail_dir == "left":
                tx, ty = box_x - cm, box_y + (bubble_h // 2)
            elif tail_dir == "right":
                tx, ty = box_x + bubble_w + cm, box_y + (bubble_h // 2)
            else:
                tx, ty = box_x + bubble_w - anchor_x_off, box_y + bubble_h + cm
            draw_thought_trail(draw, tx, ty, tail_dir, b["palette"], scale=scale)
        else:
            fill_poly, outline_pts, shadow_poly = cls._get_speech_tail_points(
                box_x, box_y, bubble_w, bubble_h, r, tail_dir, border_w, scale
            )
            draw.rounded_rectangle(
                [box_x + shadow_offset, box_y + shadow_offset, box_x + bubble_w + shadow_offset, box_y + bubble_h + shadow_offset],
                radius=r,
                fill=(0, 0, 0, 95)
            )
            draw.polygon(
                [(px + shadow_offset, py + shadow_offset) for px, py in shadow_poly],
                fill=(0, 0, 0, 95)
            )
            draw.rounded_rectangle(
                box_coords,
                radius=r,
                fill=b["palette"]["bg"],
                outline=b["palette"]["border"],
                width=border_w
            )
            draw.polygon(fill_poly, fill=b["palette"]["bg"])
            draw.line(outline_pts, fill=b["palette"]["border"], width=border_w, joint="curve")

        cur_y = box_y + padding_y
        line_positions = []
        for li, line in enumerate(wrapped):
            line_positions.append({
                "x": box_x + padding_x,
                "y": cur_y,
                "text": line,
            })
            cur_y += line_heights[li] + line_spacing

        layout_item = {
            "turn_index": int(b.get("turn_index", b_idx)),
            "slot": slot,
            "text": b["text"],
            "wrapped_lines": wrapped,
            "line_positions": line_positions,
            "canvas_width": width,
            "canvas_height": height,
            "box_x": box_x,
            "box_y": box_y,
            "bubble_w": bubble_w,
            "bubble_h": bubble_h,
            "text_x": box_x + padding_x,
            "text_y": box_y + padding_y,
            "text_font_size": b_font_size,
            "line_spacing": line_spacing,
            "bubble_type": bubble_type,
            "tail_dir": tail_dir,
            "palette": b["palette"],
        }

        if draw_text:
            text_color = tuple(b["palette"].get("text", (0, 0, 0, 255)))
            for lp in line_positions:
                ShapedTextRenderer.draw_text(
                    overlay,
                    (int(lp["x"]), int(lp["y"])),
                    lp["text"],
                    font_size=b_font_size,
                    color=text_color,  # type: ignore[arg-type]
                    bold=True,
                    italic=False,
                )

        return layout_item, new_prev_bottom

    @classmethod
    def render_sequential_turn_overlays(
        cls,
        dialogue: str,
        characters: Optional[List[Any]] = None,
        positions: Optional[List[Dict[str, Any]]] = None,
        target_width: int = 1080,
        target_height: int = 1920,
        swap_positions: bool = False,
        draw_text: bool = False,
        output_dir: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Renders an isolated transparent RGBA overlay PNG (target_width x target_height) for each
        character dialogue/thought turn using shared per-character anchors, so FFmpeg can display
        each turn one by one over the scene video with zero overlap or clutter.
        """
        bubble_data = cls._build_bubble_data(dialogue, characters)
        if not bubble_data:
            return []

        pos_by_idx, anchor_by_slot = cls._build_position_lookups(positions, bubble_data)
        out_dir = Path(output_dir) if output_dir else settings.TEMP_DIR
        out_dir.mkdir(parents=True, exist_ok=True)

        turn_layouts: List[Dict[str, Any]] = []
        for b_idx, b in enumerate(bubble_data):
            overlay = Image.new("RGBA", (target_width, target_height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            layout_item, _ = cls._draw_single_bubble_on_overlay(
                overlay=overlay,
                draw=draw,
                width=target_width,
                height=target_height,
                b=b,
                b_idx=b_idx,
                bubble_data=bubble_data,
                pos_by_idx=pos_by_idx,
                anchor_by_slot=anchor_by_slot,
                prev_bottom=0,
                swap_positions=swap_positions,
                single_turn_mode=True,
                draw_text=draw_text,
            )
            ov_path = str(out_dir / f"turn_bubble_{b_idx}_{uuid.uuid4().hex[:8]}.png")
            overlay.save(ov_path, "PNG")
            layout_item["overlay_path"] = ov_path
            turn_layouts.append(layout_item)

        return turn_layouts

    @classmethod
    def overlay_dialogue_bubbles(
        cls,
        image_path: str,
        dialogue: str,
        characters: Optional[List[Any]] = None,
        output_path: Optional[str] = None,
        positions: Optional[List[Dict[str, Any]]] = None,
        swap_positions: bool = False,
        draw_text: bool = True,
        return_layout: bool = False,
        active_turn_index: Optional[int] = None,
    ) -> Any:
        """
        Renders styled dialogue speech clouds and thought clouds onto a portrait 9:16 scene image.
        When active_turn_index is set, renders only that single sequential turn at its character's
        fixed bubble location (used for Checkpoint 3 single-turn preview).
        """
        local_image_path = MediaStorageService.ensure_local_file_sync(image_path)
        if not local_image_path or not os.path.exists(local_image_path):
            return (image_path, []) if return_layout else image_path

        if not dialogue or not dialogue.strip():
            return (image_path, []) if return_layout else image_path

        try:
            base_img = Image.open(local_image_path).convert("RGBA")
            width, height = base_img.size

            bubble_data = cls._build_bubble_data(dialogue, characters)
            if not bubble_data:
                return (image_path, []) if return_layout else image_path

            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            pos_by_idx, anchor_by_slot = cls._build_position_lookups(positions, bubble_data)
            layout_data: List[Dict[str, Any]] = []

            if active_turn_index is not None:
                safe_idx = max(0, min(len(bubble_data) - 1, int(active_turn_index)))
                layout_item, _ = cls._draw_single_bubble_on_overlay(
                    overlay=overlay,
                    draw=draw,
                    width=width,
                    height=height,
                    b=bubble_data[safe_idx],
                    b_idx=safe_idx,
                    bubble_data=bubble_data,
                    pos_by_idx=pos_by_idx,
                    anchor_by_slot=anchor_by_slot,
                    prev_bottom=0,
                    swap_positions=swap_positions,
                    single_turn_mode=True,
                    draw_text=draw_text,
                )
                layout_data.append(layout_item)
            else:
                prev_bottom = 0
                for b_idx, b in enumerate(bubble_data):
                    layout_item, prev_bottom = cls._draw_single_bubble_on_overlay(
                        overlay=overlay,
                        draw=draw,
                        width=width,
                        height=height,
                        b=b,
                        b_idx=b_idx,
                        bubble_data=bubble_data,
                        pos_by_idx=pos_by_idx,
                        anchor_by_slot=anchor_by_slot,
                        prev_bottom=prev_bottom,
                        swap_positions=swap_positions,
                        single_turn_mode=False,
                        draw_text=draw_text,
                    )
                    layout_data.append(layout_item)

            final_img = Image.alpha_composite(base_img, overlay).convert("RGB")

            if not output_path:
                p = Path(local_image_path)
                stem = p.stem
                if not stem.endswith("_bubbles"):
                    stem = f"{stem}_bubbles"
                output_path = str(settings.MEDIA_DIR / f"{stem}{p.suffix or '.png'}")

            final_img.save(output_path, quality=95)
            logger.info(f"Dialogue speech/thought bubbles rendered: {output_path}")
            if return_layout:
                return output_path, layout_data
            return output_path

        except Exception as e:
            logger.error(f"Failed to overlay dialogue bubbles on {image_path}: {e}", exc_info=True)
            if return_layout:
                return image_path, []
            return image_path
