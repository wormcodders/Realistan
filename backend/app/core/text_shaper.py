import logging
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

try:
    import uharfbuzz as hb
    import freetype
    HAS_HARFBUZZ = True
except Exception:
    hb = None
    freetype = None
    HAS_HARFBUZZ = False

logger = logging.getLogger("TextShaper")

_SHAPER_LOCK = threading.RLock()

# Cached font handles & glyph bitmaps
_FONT_DATA_CACHE: Dict[Tuple[str, int], Tuple[Any, Any, Any]] = {}
_HB_FONT_CACHE: Dict[Tuple[str, int, int], Any] = {}
_GLYPH_BITMAP_CACHE: Dict[Tuple[str, int, int, int], Tuple[int, int, int, int, Optional[bytes]]] = {}
_CHARMAP_CACHE: Dict[Tuple[str, int, int], bool] = {}


def _is_devanagari_cp(cp: int) -> bool:
    return (
        0x0900 <= cp <= 0x097F
        or 0x1CD0 <= cp <= 0x1CFF
        or 0xA8E0 <= cp <= 0xA8FF
        or cp in (0x200C, 0x200D)
    )


def _is_neutral_cp(cp: int) -> bool:
    ch = chr(cp)
    return ch.isspace() or ch in ",.!?;:'\"-–—()[]{}/\\@#$%^&*+=~`|।॥"


@lru_cache(maxsize=16)
def resolve_font_pair(bold: bool = True, italic: bool = False) -> Dict[str, Optional[Tuple[str, int]]]:
    """
    Resolves best available TrueType/OpenType font paths for Devanagari + Latin across Windows & Linux.
    Returns {'deva': (path, face_index), 'latn': (path, face_index)}.
    """
    deva_candidates: List[Tuple[str, int]] = []
    latn_candidates: List[Tuple[str, int]] = []

    nirmala_idx = 1 if bold else 0
    if bold:
        deva_candidates.extend([
            ("C:/Windows/Fonts/Nirmala.ttc", nirmala_idx),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-SemiBold.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf", 0),
        ])
        latn_candidates.extend([
            ("C:/Windows/Fonts/Nirmala.ttc", nirmala_idx),
            ("C:/Windows/Fonts/segoeuib.ttf", 0),
            ("C:/Windows/Fonts/arialbd.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
        ])
    else:
        deva_candidates.extend([
            ("C:/Windows/Fonts/Nirmala.ttc", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf", 0),
        ])
        latn_candidates.extend([
            ("C:/Windows/Fonts/Nirmala.ttc", 0),
            ("C:/Windows/Fonts/segoeui.ttf", 0),
            ("C:/Windows/Fonts/arial.ttf", 0),
            ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
        ])

    # Dynamic Linux font directory fallback discovery (handles Debian/Ubuntu font subdirs)
    linux_fonts_root = Path("/usr/share/fonts")
    if os.name != "nt" and linux_fonts_root.exists():
        for pat in (
            "*Devanagari*Bold*.ttf" if bold else "*Devanagari*Regular*.ttf",
            "*Devanagari*.ttf",
        ):
            for fp in sorted(linux_fonts_root.rglob(pat)):
                cand = (str(fp), 0)
                if cand not in deva_candidates:
                    deva_candidates.append(cand)
        for pat in (
            "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf",
            "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        ):
            for fp in sorted(linux_fonts_root.rglob(pat)):
                cand = (str(fp), 0)
                if cand not in latn_candidates:
                    latn_candidates.append(cand)

    deva_choice = next((c for c in deva_candidates if os.path.exists(c[0])), None)
    latn_choice = next((c for c in latn_candidates if os.path.exists(c[0])), None)
    if not deva_choice:
        deva_choice = latn_choice
    if not latn_choice:
        latn_choice = deva_choice
    return {"deva": deva_choice, "latn": latn_choice}


def _get_faces(font_path: str, face_idx: int):
    key = (font_path, face_idx)
    if key not in _FONT_DATA_CACHE:
        raw = Path(font_path).read_bytes()
        hb_blob = hb.Blob(raw)
        hb_face = hb.Face(hb_blob, face_idx)
        ft_face = freetype.Face(font_path, index=face_idx)
        _FONT_DATA_CACHE[key] = (hb_blob, hb_face, ft_face)
    return _FONT_DATA_CACHE[key]


def _get_hb_font_and_ft(font_path: str, face_idx: int, font_size: int):
    _, hb_face, ft_face = _get_faces(font_path, face_idx)
    ft_face.set_pixel_sizes(0, max(1, int(font_size)))
    hb_key = (font_path, face_idx, int(font_size))
    hb_font = _HB_FONT_CACHE.get(hb_key)
    if hb_font is None:
        hb_font = hb.Font(hb_face)
        hb_font.scale = (int(font_size) * 64, int(font_size) * 64)
        _HB_FONT_CACHE[hb_key] = hb_font
    return hb_font, ft_face


def _has_char(font_path: str, face_idx: int, cp: int) -> bool:
    key = (font_path, face_idx, cp)
    cached = _CHARMAP_CACHE.get(key)
    if cached is not None:
        return cached
    _, _, ft_face = _get_faces(font_path, face_idx)
    present = ft_face.get_char_index(cp) != 0
    _CHARMAP_CACHE[key] = present
    return present


def _segment_runs(text: str, pair: Dict[str, Optional[Tuple[str, int]]]) -> List[Tuple[str, str, Tuple[str, int]]]:
    """
    Splits text into contiguous runs tagged by OpenType script ('Deva' vs 'Latn')
    and verifies font glyph coverage so mixed English + Hindi dialogues shape properly.
    """
    if not text:
        return []
    deva_font = pair.get("deva")
    latn_font = pair.get("latn")
    if not deva_font and not latn_font:
        return []

    def _pick_script_for_char(ch: str, prev_script: str, next_non_neutral: str) -> str:
        cp = ord(ch)
        if _is_devanagari_cp(cp):
            return "Deva"
        if _is_neutral_cp(cp):
            return prev_script or next_non_neutral or "Latn"
        return "Latn"

    # Precompute next non-neutral script per position for leading spaces/punctuation
    next_scripts = ["Latn"] * len(text)
    cur_future = "Latn"
    for i in range(len(text) - 1, -1, -1):
        cp = ord(text[i])
        if _is_devanagari_cp(cp):
            cur_future = "Deva"
        elif not _is_neutral_cp(cp):
            cur_future = "Latn"
        next_scripts[i] = cur_future

    runs: List[Tuple[str, str, Tuple[str, int]]] = []
    cur_chars: List[str] = []
    cur_script = ""
    cur_font: Optional[Tuple[str, int]] = None
    prev_resolved_script = ""

    for i, ch in enumerate(text):
        cp = ord(ch)
        sc = _pick_script_for_char(ch, prev_resolved_script, next_scripts[i])
        prev_resolved_script = sc
        primary = deva_font if sc == "Deva" else latn_font
        secondary = latn_font if sc == "Deva" else deva_font

        chosen = primary
        if chosen and not ch.isspace() and not _has_char(chosen[0], chosen[1], cp):
            if secondary and _has_char(secondary[0], secondary[1], cp):
                chosen = secondary
                sc = "Latn" if chosen == latn_font and sc == "Deva" and not _is_devanagari_cp(cp) else sc

        if chosen is None:
            continue

        if cur_chars and (sc != cur_script or chosen != cur_font):
            runs.append(("".join(cur_chars), cur_script, cur_font))  # type: ignore[arg-type]
            cur_chars = [ch]
            cur_script = sc
            cur_font = chosen
        else:
            if not cur_chars:
                cur_script = sc
                cur_font = chosen
            cur_chars.append(ch)

    if cur_chars and cur_font is not None:
        runs.append(("".join(cur_chars), cur_script, cur_font))

    return runs


def _shape_run(run_text: str, script: str, font_spec: Tuple[str, int], font_size: int):
    font_path, face_idx = font_spec
    hb_font, ft_face = _get_hb_font_and_ft(font_path, face_idx, font_size)
    buf = hb.Buffer()
    buf.add_str(run_text)
    buf.direction = "ltr"
    buf.script = script
    buf.language = "hi" if script == "Deva" else "en"
    hb.shape(hb_font, buf)
    return buf, ft_face


def _load_glyph_cached(font_spec: Tuple[str, int], ft_face: Any, size_px: int, gid: int) -> Tuple[int, int, int, int, Optional[bytes]]:
    g_key = (font_spec[0], font_spec[1], size_px, gid)
    cached_g = _GLYPH_BITMAP_CACHE.get(g_key)
    if cached_g is not None:
        return cached_g

    ft_face.load_glyph(gid, freetype.FT_LOAD_RENDER)
    slot = ft_face.glyph
    bmp = slot.bitmap
    if bmp.width > 0 and bmp.rows > 0:
        if bmp.pitch == bmp.width:
            raw = bytes(bmp.buffer)
        else:
            raw = b"".join(
                bytes(bmp.buffer[r * bmp.pitch : r * bmp.pitch + bmp.width])
                for r in range(bmp.rows)
            )
        cached_g = (bmp.width, bmp.rows, slot.bitmap_left, slot.bitmap_top, raw)
    else:
        cached_g = (0, 0, 0, 0, None)
    _GLYPH_BITMAP_CACHE[g_key] = cached_g
    return cached_g


class ShapedTextRenderer:
    """
    Thread-safe HarfBuzz + FreeType text measurer and compositor for Pillow RGBA images.
    Guarantees accurate Devanagari/Hindi matra reordering (e.g. बारिश, ज़िंदगी) and conjunct
    ligatures (e.g. नमस्ते, कृष्ण) alongside Latin characters across Windows & Linux.
    """

    @staticmethod
    def _fallback_pil_font(font_size: int, bold: bool = True) -> ImageFont.ImageFont:
        pair = resolve_font_pair(bold=bold)
        choice = pair.get("deva") or pair.get("latn")
        if choice and os.path.exists(choice[0]):
            try:
                return ImageFont.truetype(choice[0], font_size, index=choice[1])
            except Exception:
                pass
        return ImageFont.load_default()

    @classmethod
    def get_line_metrics(cls, font_size: int, bold: bool = True, italic: bool = False) -> Tuple[int, int, int]:
        """Returns (ascender_px, descender_px, line_height_px) for the active font size."""
        size_px = max(10, int(round(font_size)))
        if not HAS_HARFBUZZ:
            pil_f = cls._fallback_pil_font(size_px, bold=bold)
            asc, desc = pil_f.getmetrics()
            return asc, desc, max(size_px, asc + desc)

        pair = resolve_font_pair(bold=bold, italic=italic)
        fonts = [f for f in (pair.get("deva"), pair.get("latn")) if f is not None]
        if not fonts:
            return size_px, int(size_px * 0.25), int(size_px * 1.25)

        with _SHAPER_LOCK:
            max_asc = 0
            max_desc = 0
            for fp, fidx in set(fonts):
                _, ft_face = _get_hb_font_and_ft(fp, fidx, size_px)
                asc = int(round(ft_face.size.ascender / 64.0))
                desc = int(round(abs(ft_face.size.descender) / 64.0))
                max_asc = max(max_asc, asc)
                max_desc = max(max_desc, desc)
            line_h = max(int(round(size_px * 1.15)), max_asc + max_desc)
            return max_asc, max_desc, line_h

    @classmethod
    def measure_text(cls, text: str, font_size: int, bold: bool = True, italic: bool = False) -> Tuple[int, int]:
        """Returns shaped pixel (width, height) for a single line of text."""
        size_px = max(10, int(round(font_size)))
        if not text:
            _, _, lh = cls.get_line_metrics(size_px, bold=bold, italic=italic)
            return 0, lh

        if not HAS_HARFBUZZ:
            pil_f = cls._fallback_pil_font(size_px, bold=bold)
            tmp = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
            d = ImageDraw.Draw(tmp)
            bbox = d.textbbox((0, 0), text, font=pil_f)
            return max(0, int(bbox[2] - bbox[0])), max(size_px, int(bbox[3] - min(0, bbox[1])))

        pair = resolve_font_pair(bold=bold, italic=italic)
        runs = _segment_runs(text, pair)
        if not runs:
            _, _, lh = cls.get_line_metrics(size_px, bold=bold, italic=italic)
            return 0, lh

        asc_px, desc_px, metric_h = cls.get_line_metrics(size_px, bold=bold, italic=italic)
        pen_x = 0.0
        min_x = 0.0
        max_x = 0.0
        min_y = 0.0
        max_y = float(metric_h)

        with _SHAPER_LOCK:
            for run_text, script, font_spec in runs:
                buf, ft_face = _shape_run(run_text, script, font_spec, size_px)
                for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
                    gw, gh, b_left, b_top, raw = _load_glyph_cached(font_spec, ft_face, size_px, info.codepoint)
                    if gw > 0 and gh > 0 and raw is not None:
                        gx0 = pen_x + (pos.x_offset / 64.0) + b_left
                        gy0 = asc_px - (pos.y_offset / 64.0) - b_top
                        min_x = min(min_x, gx0)
                        max_x = max(max_x, gx0 + gw)
                        min_y = min(min_y, gy0)
                        max_y = max(max_y, gy0 + gh)
                    pen_x += pos.x_advance / 64.0

        width_px = max(int(round(pen_x)), int(round(max_x - min_x)))
        height_px = max(metric_h, int(round(max_y - min(0.0, min_y))))
        return width_px, height_px

    @classmethod
    def draw_text(
        cls,
        canvas: Image.Image,
        xy: Tuple[int, int],
        text: str,
        font_size: int,
        color: Tuple[int, int, int, int] = (0, 0, 0, 255),
        bold: bool = True,
        italic: bool = False,
    ) -> int:
        """
        Draws HarfBuzz-shaped single-line text onto `canvas` starting top-left at `xy`.
        Returns the final pixel x-advance.
        """
        if not text:
            return int(xy[0])
        size_px = max(10, int(round(font_size)))
        x_start, y_start = int(round(xy[0])), int(round(xy[1]))

        if not HAS_HARFBUZZ:
            pil_f = cls._fallback_pil_font(size_px, bold=bold)
            d = ImageDraw.Draw(canvas)
            d.text((x_start, y_start), text, fill=color, font=pil_f)
            bbox = d.textbbox((x_start, y_start), text, font=pil_f)
            return int(bbox[2])

        pair = resolve_font_pair(bold=bold, italic=italic)
        runs = _segment_runs(text, pair)
        if not runs:
            return x_start

        asc_px, _, _ = cls.get_line_metrics(size_px, bold=bold, italic=italic)
        pen_x = float(x_start)
        baseline_y = float(y_start + asc_px)
        cw, ch = canvas.size
        col_rgba = (int(color[0]), int(color[1]), int(color[2]), 255)
        alpha_scale = max(0.0, min(1.0, (color[3] if len(color) > 3 else 255) / 255.0))

        with _SHAPER_LOCK:
            for run_text, script, font_spec in runs:
                buf, ft_face = _shape_run(run_text, script, font_spec, size_px)
                for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
                    gw, gh, b_left, b_top, raw = _load_glyph_cached(font_spec, ft_face, size_px, info.codepoint)
                    if gw > 0 and gh > 0 and raw is not None:
                        gx = int(round(pen_x + (pos.x_offset / 64.0) + b_left))
                        gy = int(round(baseline_y - (pos.y_offset / 64.0) - b_top))
                        if gx < cw and gy < ch and gx + gw > 0 and gy + gh > 0:
                            alpha_img = Image.frombytes("L", (gw, gh), raw)
                            if alpha_scale < 0.999:
                                alpha_img = alpha_img.point(lambda p: int(p * alpha_scale))
                            glyph_rgba = Image.new("RGBA", (gw, gh), col_rgba)
                            glyph_rgba.putalpha(alpha_img)

                            # Clip cleanly if glyph slightly overhangs image bounds
                            sx0 = max(0, -gx)
                            sy0 = max(0, -gy)
                            sx1 = min(gw, cw - gx)
                            sy1 = min(gh, ch - gy)
                            if sx1 > sx0 and sy1 > sy0:
                                if sx0 > 0 or sy0 > 0 or sx1 < gw or sy1 < gh:
                                    glyph_rgba = glyph_rgba.crop((sx0, sy0, sx1, sy1))
                                canvas.alpha_composite(glyph_rgba, (max(0, gx), max(0, gy)))
                    pen_x += pos.x_advance / 64.0

        return int(round(pen_x))
