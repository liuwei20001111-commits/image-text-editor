import difflib
import io
import os
import sys
import ctypes
import threading
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk, ImageGrab

# Optional OCR engine (RapidOCR) for automatic Chinese/English text recognition
try:
    from rapidocr_onnxruntime import RapidOCR
    HAS_OCR = True
except Exception:
    RapidOCR = None
    HAS_OCR = False

# Enable HiDPI awareness on Windows
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass



def draw_text_line_anchored(
    draw: ImageDraw.ImageDraw,
    x: float,
    baseline_y: float,
    text: str,
    fill: str,
    font: ImageFont.ImageFont,
    align: str = "left",
    letter_spacing: float = 0.0,
):
    """Draw a single line of text anchored on baseline_y with optional letter spacing."""
    if not letter_spacing:
        anchor_map = {"left": "ls", "center": "ms", "right": "rs"}
        try:
            draw.text((x, baseline_y), text, fill=fill, font=font, anchor=anchor_map.get(align, "ls"))
        except Exception:
            draw.text((x, baseline_y), text, fill=fill, font=font)
        return

    chars = list(text)
    if not chars:
        return
    advs = []
    for ch in chars:
        try:
            advs.append(float(font.getlength(ch)))
        except Exception:
            bb = font.getbbox(ch)
            advs.append(float(bb[2] - bb[0]))
    total_w = sum(advs) + letter_spacing * max(0, len(chars) - 1)

    cur_x = x
    if align == "center":
        cur_x = x - total_w / 2.0
    elif align == "right":
        cur_x = x - total_w

    for ch, adv in zip(chars, advs):
        try:
            draw.text((cur_x, baseline_y), ch, fill=fill, font=font, anchor="ls")
        except Exception:
            draw.text((cur_x, baseline_y), ch, fill=fill, font=font)
        cur_x += adv + letter_spacing


def copy_image_to_clipboard(img: Image.Image) -> bool:
    """Copy a PIL Image to the Windows clipboard as CF_DIB using pure ctypes."""
    if sys.platform != "win32":
        return False

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="BMP")
    dib_data = buf.getvalue()[14:]

    CF_DIB = 8
    GHND = 0x0042

    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_bool

    h_mem = kernel32.GlobalAlloc(GHND, len(dib_data))
    if not h_mem:
        return False

    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return False
    ctypes.memmove(ptr, dib_data, len(dib_data))
    kernel32.GlobalUnlock(h_mem)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(h_mem)
        return False
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_DIB, h_mem):
            kernel32.GlobalFree(h_mem)
            return False
        return True
    finally:
        user32.CloseClipboard()


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(r))):02x}{max(0, min(255, int(g))):02x}{max(0, min(255, int(b))):02x}"


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    s = hex_str.lstrip("#")
    if len(s) != 6:
        return (0, 0, 0)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def find_windows_fonts() -> dict[str, str]:
    """Locate common Chinese & English fonts (Regular + Bold) on Windows."""
    candidates = {
        "微软雅黑 (常规)": [
            r"C:\Windows\Fonts\msyh.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        ],
        "微软雅黑 (粗体)": [
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\msyh.ttc",
        ],
        "Segoe UI (常规)": [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ],
        "Segoe UI (粗体)": [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
        ],
        "Arial (常规)": [
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ],
        "Arial (粗体)": [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ],
        "黑体 (SimHei)": [
            r"C:\Windows\Fonts\simhei.ttf",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        ],
        "宋体 (SimSun)": [
            r"C:\Windows\Fonts\simsun.ttc",
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        ],
        "楷体 (KaiTi)": [
            r"C:\Windows\Fonts\simkai.ttf",
        ],
    }
    found = {}
    for label, paths in candidates.items():
        for p in paths:
            if os.path.exists(p):
                found[label] = p
                break
    if not found:
        found["默认字体 (Default)"] = ""
    return found


def solve_font_size_for_height(font_path: str, target_ink_h: int, sample_text: str) -> int:
    """Binary-search Pillow font_size so rendered ink height matches target_ink_h."""
    if not font_path or target_ink_h <= 4:
        return max(12, target_ink_h)

    probe = sample_text.strip() or "测试Ag"
    probe = probe.splitlines()[0][:16]

    low, high = 6, 300
    best_size = max(12, int(round(target_ink_h)))
    best_diff = 10**9

    while low <= high:
        mid = (low + high) // 2
        try:
            f = ImageFont.truetype(font_path, mid)
            bbox = f.getbbox(probe)
            ink_h = bbox[3] - bbox[1]
        except Exception:
            break
        diff = abs(ink_h - target_ink_h)
        if diff < best_diff:
            best_diff = diff
            best_size = mid
        if ink_h < target_ink_h:
            low = mid + 1
        elif ink_h > target_ink_h:
            high = mid - 1
        else:
            return mid
    return best_size


def estimate_is_bold(fg_mask: np.ndarray, tight_h: int) -> bool:
    """Estimate whether strokes are bold from horizontal run-lengths relative to text height."""
    if tight_h <= 6 or np.sum(fg_mask) < 8:
        return False
    runs = []
    h, w = fg_mask.shape
    for y in range(h):
        row = fg_mask[y]
        cur = 0
        for x in range(w):
            if row[x]:
                cur += 1
            elif cur > 0:
                runs.append(cur)
                cur = 0
        if cur > 0:
            runs.append(cur)
    if not runs:
        return False
    med_stroke = float(np.median(runs))
    return (med_stroke / max(1, tight_h)) >= 0.135


def pick_best_font_name(
    fonts_map: dict[str, str],
    text: str,
    is_bold: bool,
    tight_box: tuple[int, int, int, int],
    fallback_name: str,
) -> str:
    """
    Automatically pick the best matching system font (Chinese vs Latin, Regular vs Bold)
    and compare rendered width/height aspect ratio against the original box.
    """
    cjk = has_cjk(text)
    if cjk:
        candidates = (
            ["微软雅黑 (粗体)", "黑体 (SimHei)", "微软雅黑 (常规)"]
            if is_bold
            else ["微软雅黑 (常规)", "宋体 (SimSun)", "楷体 (KaiTi)"]
        )
    else:
        candidates = (
            ["Segoe UI (粗体)", "Arial (粗体)", "Segoe UI (常规)"]
            if is_bold
            else ["Segoe UI (常规)", "Arial (常规)", "微软雅黑 (常规)"]
        )

    avail = [c for c in candidates if c in fonts_map]
    if not avail:
        return fallback_name

    tw_orig = max(1, tight_box[2] - tight_box[0])
    th_orig = max(1, tight_box[3] - tight_box[1])
    orig_ratio = tw_orig / th_orig

    probe = text.strip().splitlines()[0] if text.strip() else ""
    if len(probe) < 2:
        return avail[0]

    best_name = avail[0]
    best_err = 10**9
    for name in avail:
        fp = fonts_map[name]
        if not fp:
            continue
        sz = solve_font_size_for_height(fp, th_orig, probe)
        try:
            f = ImageFont.truetype(fp, sz)
            bb = f.getbbox(probe)
            rw = max(1, bb[2] - bb[0])
            rh = max(1, bb[3] - bb[1])
            err = abs((rw / rh) - orig_ratio)
            if err < best_err:
                best_err = err
                best_name = name
        except Exception:
            continue
    return best_name


def analyze_text_region(
    src_img: Image.Image,
    box: tuple[int, int, int, int],
    fonts_map: dict[str, str],
    sample_text: str = "",
    fallback_font: str = "",
) -> dict:
    """
    Analyze a bounding box (x1, y1, x2, y2) on src_img:
    1. Estimate background color from 2px perimeter.
    2. Separate foreground text pixels via perceptual distance + Otsu threshold.
    3. Extract unbiased original font color from the [35%, 85%] contrast percentile band.
    4. Detect Bold vs Regular stroke width & best matching system font + calibrated font size.
    """
    w_img, h_img = src_img.size
    x1 = max(0, min(w_img - 1, int(box[0])))
    y1 = max(0, min(h_img - 1, int(box[1])))
    x2 = max(x1 + 8, min(w_img, int(box[2])))
    y2 = max(y1 + 8, min(h_img, int(box[3])))

    crop = src_img.crop((x1, y1, x2, y2)).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32)
    h, w, _ = arr.shape

    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:2, :] = True
    border_mask[-2:, :] = True
    border_mask[:, :2] = True
    border_mask[:, -2:] = True
    bg_pixels = arr[border_mask]
    est_bg = np.median(bg_pixels, axis=0)

    diff = arr - est_bg
    dist = np.sqrt(2.0 * diff[:, :, 0] ** 2 + 4.0 * diff[:, :, 1] ** 2 + 3.0 * diff[:, :, 2] ** 2)
    max_dist = float(np.max(dist))

    threshold = max(28.0, max_dist * 0.35)
    if max_dist > 20.0:
        bins = 64
        hist, _ = np.histogram(dist.ravel(), bins=bins, range=(0.0, max_dist))
        total = dist.size
        sum_all = np.sum(np.arange(bins) * hist)
        sum_b = 0.0
        w_b = 0
        max_var = 0.0
        best_bin = 20
        for b in range(bins):
            w_b += int(hist[b])
            if w_b == 0:
                continue
            w_f = total - w_b
            if w_f == 0:
                break
            sum_b += b * hist[b]
            m_b = sum_b / w_b
            m_f = (sum_all - sum_b) / w_f
            var_between = w_b * w_f * (m_b - m_f) ** 2
            if var_between > max_var:
                max_var = var_between
                best_bin = b
        threshold = max(24.0, (best_bin / (bins - 1)) * max_dist)

    fg_mask = dist >= threshold
    fg_count = int(np.sum(fg_mask))

    tight_box = (x1, y1, x2, y2)
    is_bold = False
    best_font = fallback_font
    est_size = max(14, int(round(h * 0.85)))

    if fg_count >= 4:
        fg_rgb = arr[fg_mask]
        fg_dist = dist[fg_mask]
        order = np.argsort(fg_dist)
        lo_idx = int(fg_count * 0.35)
        hi_idx = max(lo_idx + 1, int(fg_count * 0.85))
        band_rgb = fg_rgb[order[lo_idx:hi_idx]]
        est_fg = np.median(band_rgb, axis=0)

        row_counts = np.sum(fg_mask, axis=1)
        col_counts = np.sum(fg_mask, axis=0)
        valid_rows = np.where(row_counts >= max(1, int(w * 0.015)))[0]
        valid_cols = np.where(col_counts >= 1)[0]
        if len(valid_rows) > 0 and len(valid_cols) > 0:
            min_fy, max_fy = int(valid_rows[0]), int(valid_rows[-1])
            min_fx, max_fx = int(valid_cols[0]), int(valid_cols[-1])
        else:
            ys, xs = np.where(fg_mask)
            min_fy, max_fy = int(np.min(ys)), int(np.max(ys))
            min_fx, max_fx = int(np.min(xs)), int(np.max(xs))

        tight_h = max(8, max_fy - min_fy + 1)
        tight_box = (x1 + min_fx, y1 + min_fy, x1 + max_fx + 1, y1 + max_fy + 1)
        sub_mask = fg_mask[min_fy : max_fy + 1, min_fx : max_fx + 1]
        is_bold = estimate_is_bold(sub_mask, tight_h)
        best_font = pick_best_font_name(fonts_map, sample_text, is_bold, tight_box, fallback_font)
        font_path = fonts_map.get(best_font, "")
        est_size = solve_font_size_for_height(font_path, tight_h, sample_text)
    else:
        max_idx = np.unravel_index(np.argmax(dist), dist.shape)
        est_fg = arr[max_idx]

    return {
        "fg_hex": rgb_to_hex(est_fg[0], est_fg[1], est_fg[2]),
        "bg_hex": rgb_to_hex(est_bg[0], est_bg[1], est_bg[2]),
        "font_size": est_size,
        "font_name": best_font,
        "is_bold": is_bold,
        "tight_box": tight_box,
    }


def detect_text_boxes_fallback(src_img: Image.Image) -> list[tuple[int, int, int, int]]:
    """Fast edge-contrast connected-component detector when OCR is unavailable."""
    w, h = src_img.size
    scale = max(1, max(w, h) // 600)
    sw, sh = max(16, w // scale), max(16, h // scale)
    gray = np.asarray(src_img.resize((sw, sh), Image.Resampling.BILINEAR).convert("L"), dtype=np.int16)

    edge = np.zeros((sh, sw), dtype=np.uint8)
    edge[:, :-1] |= (np.abs(gray[:, 1:] - gray[:, :-1]) > 24).astype(np.uint8)
    edge[:-1, :] |= (np.abs(gray[1:, :] - gray[:-1, :]) > 24).astype(np.uint8)

    dil_x = max(4, 12 // scale)
    dil_y = max(1, 2 // scale)
    dilated = np.zeros_like(edge)
    for dy in range(-dil_y, dil_y + 1):
        for dx in range(-dil_x, dil_x + 1):
            y_src = slice(max(0, -dy), sh - max(0, dy))
            y_dst = slice(max(0, dy), sh - max(0, -dy))
            x_src = slice(max(0, -dx), sw - max(0, dx))
            x_dst = slice(max(0, dx), sw - max(0, -dx))
            dilated[y_dst, x_dst] |= edge[y_src, x_src]

    visited = np.zeros_like(dilated, dtype=bool)
    boxes = []
    for y in range(sh):
        for x in range(sw):
            if not dilated[y, x] or visited[y, x]:
                continue
            stack = [(y, x)]
            visited[y, x] = True
            min_x = max_x = x
            min_y = max_y = y
            cnt = 0
            while stack:
                cy, cx = stack.pop()
                cnt += 1
                min_x, max_x = min(min_x, cx), max(max_x, cx)
                min_y, max_y = min(min_y, cy), max(max_y, cy)
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < sh and 0 <= nx < sw and dilated[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))
            bw = (max_x - min_x + 1) * scale
            bh = (max_y - min_y + 1) * scale
            if bw > 28 and 12 < bh < h * 0.28 and (bw / max(1, bh)) > 1.2 and cnt > 25:
                boxes.append((
                    max(0, min_x * scale - 4),
                    max(0, min_y * scale - 4),
                    min(w, (max_x + 1) * scale + 4),
                    min(h, (max_y + 1) * scale + 4),
                ))
    return boxes[:30]


def erase_region_smart(
    base_img: Image.Image,
    src_img: Image.Image,
    box: tuple[int, int, int, int],
    pad: int,
    mode: str,
    bg_hex: str,
) -> Image.Image:
    """Erase old text using smart bilinear edge interpolation or solid fill."""
    if mode == "none":
        return base_img

    w_img, h_img = src_img.size
    x1 = max(0, int(box[0] - pad))
    y1 = max(0, int(box[1] - pad))
    x2 = min(w_img, int(box[2] + pad))
    y2 = min(h_img, int(box[3] + pad))
    w = x2 - x1
    h = y2 - y1
    if w <= 0 or h <= 0:
        return base_img

    out = base_img.copy()
    if mode == "solid":
        draw = ImageDraw.Draw(out)
        draw.rectangle([x1, y1, x2, y2], fill=hex_to_rgb(bg_hex))
        return out

    src_arr = np.asarray(src_img.convert("RGB"), dtype=np.float32)
    sx1 = max(0, x1 - 1)
    sy1 = max(0, y1 - 1)
    sx2 = min(w_img - 1, x2)
    sy2 = min(h_img - 1, y2)

    u = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
    v = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]

    bg_rgb = np.array(hex_to_rgb(bg_hex), dtype=np.float32)

    def clean_edge(edge_arr):
        d = np.sqrt(np.sum((edge_arr - bg_rgb) ** 2, axis=-1, keepdims=True))
        return np.where(d > 28.0, bg_rgb, edge_arr)

    left = clean_edge(src_arr[y1:y2, sx1, :][:, None, :])
    right = clean_edge(src_arr[y1:y2, sx2, :][:, None, :])
    top = clean_edge(src_arr[sy1, x1:x2, :][None, :, :])
    bottom = clean_edge(src_arr[sy2, x1:x2, :][None, :, :])

    w_l = 1.0 / (u + 0.08)
    w_r = 1.0 / (1.0 - u + 0.08)
    w_t = 1.0 / (v + 0.08)
    w_b = 1.0 / (1.0 - v + 0.08)
    w_sum = w_l + w_r + w_t + w_b

    patch = (left * w_l + right * w_r + top * w_t + bottom * w_b) / w_sum
    patch_img = Image.fromarray(np.clip(patch, 0, 255).astype(np.uint8), mode="RGB")
    out.paste(patch_img, (x1, y1))
    return out


def render_partial_diff_if_possible(
    img: Image.Image,
    src_img: Image.Image,
    layer: dict,
    fonts_map: dict[str, str],
) -> Image.Image | None:
    """
    When the user only modified part of a single-line text (e.g. changing a few digits
    or one word), only erase & redraw the changed horizontal span using that exact
    span's local color, bold weight, and font size—leaving unchanged words 100% original!
    """
    orig = layer.get("orig_text", "")
    new_text = layer.get("text", "")
    if not orig or orig == new_text or "\n" in orig or "\n" in new_text:
        return None
    if layer.get("manual_override", False) or layer.get("moved", False):
        return None

    sm = difflib.SequenceMatcher(None, orig, new_text)
    opcodes = [op for op in sm.get_opcodes() if op[0] != "equal"]
    if len(opcodes) != 1:
        return None

    tag, i1, i2, j1, j2 = opcodes[0]
    if tag != "replace" or (i2 - i1) == 0 or (j2 - j1) == 0:
        return None
    # Only use partial diff when the edit is a localized sub-span (< 65% of the line)
    if (i2 - i1) / max(1, len(orig)) > 0.65:
        return None

    x1, y1, x2, y2 = layer["box"]
    total_w = max(1, x2 - x1)
    fpath = fonts_map.get(layer["font_name"], "")
    try:
        ref_font = ImageFont.truetype(fpath, layer["font_size"]) if fpath else ImageFont.load_default()
        full_len = max(1.0, float(ref_font.getlength(orig)))
        sub_x1 = x1 + int(round((float(ref_font.getlength(orig[:i1])) / full_len) * total_w))
        sub_x2 = x1 + int(round((float(ref_font.getlength(orig[:i2])) / full_len) * total_w))
    except Exception:
        sub_x1 = x1 + int(round((i1 / len(orig)) * total_w))
        sub_x2 = x1 + int(round((i2 / len(orig)) * total_w))

    # Snap sub_x1 / sub_x2 to nearest whitespace column so neighboring glyphs are never clipped
    try:
        line_crop = src_img.crop((x1, y1, x2, y2)).convert("RGB")
        line_arr = np.asarray(line_crop, dtype=np.float32)
        bg_ref = np.array(hex_to_rgb(layer["extracted_bg"]), dtype=np.float32)
        line_dist = np.sqrt(np.sum((line_arr - bg_ref) ** 2, axis=2))
        col_ink = np.sum(line_dist > 28.0, axis=0)

        def snap_gap(gx: int) -> int:
            rel = max(0, min(len(col_ink) - 1, gx - x1))
            best_r = rel
            best_v = col_ink[rel]
            for offset in range(1, 9):
                for cand in (rel - offset, rel + offset):
                    if 0 <= cand < len(col_ink) and col_ink[cand] < best_v:
                        best_v = col_ink[cand]
                        best_r = cand
                        if best_v == 0:
                            return x1 + best_r
            return x1 + best_r

        if i1 > 0:
            sub_x1 = snap_gap(sub_x1)
        if i2 < len(orig):
            sub_x2 = snap_gap(sub_x2)
    except Exception:
        pass

    if sub_x2 - sub_x1 < 4:
        return None

    sub_orig = orig[i1:i2]
    sub_new = new_text[j1:j2]
    # Analyze ONLY the changed sub-region for exact local color, bold weight & size
    local_info = analyze_text_region(
        src_img,
        (max(0, sub_x1 - 2), max(0, y1 - 2), min(src_img.width, sub_x2 + 2), min(src_img.height, y2 + 2)),
        fonts_map,
        sub_orig,
        layer["font_name"],
    )

    out = erase_region_smart(
        img,
        src_img,
        (sub_x1 - 1, y1 - 1, sub_x2 + 1, y2 + 1),
        layer["pad"],
        layer["erase_mode"],
        local_info["bg_hex"],
    )
    draw = ImageDraw.Draw(out)
    local_fpath = fonts_map.get(local_info["font_name"], fpath)
    try:
        font = ImageFont.truetype(local_fpath, local_info["font_size"]) if local_fpath else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    # Lock typographic baseline to the original line so letters never jump up/down
    try:
        orig_line_bb = ref_font.getbbox(orig, anchor="ls")
        baseline_y = y1 - orig_line_bb[1]
        sub_bb = font.getbbox(sub_new, anchor="ls")
        lx1, _ly1, lx2, _ly2 = local_info["tight_box"]
        sub_w = sub_bb[2] - sub_bb[0]
        tx = lx1 + (lx2 - lx1 - sub_w) / 2 - sub_bb[0]
        draw.text((tx, baseline_y), sub_new, fill=local_info["fg_hex"], font=font, anchor="ls")
    except Exception:
        lx1, ly1, lx2, ly2 = local_info["tight_box"]
        bb = draw.textbbox((0, 0), sub_new, font=font)
        tx = lx1 + (lx2 - lx1 - (bb[2] - bb[0])) / 2 - bb[0]
        ty = ly1 + (ly2 - ly1 - (bb[3] - bb[1])) / 2 - bb[1]
        draw.text((tx, ty), sub_new, fill=local_info["fg_hex"], font=font)
    return out


class ImageTextEditorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("原色图文字编辑器 (Windows 桌面版)")
        self.root.geometry("1240x800")
        self.root.minsize(960, 640)

        self.fonts_map = find_windows_fonts()
        self.docs: list[dict] = []
        self.active_doc_idx: int = -1

        self.tk_img = None
        self.ocr_engine = None
        self.is_scanning = False

        self.mode: str = "draw"
        self.is_comparing: bool = False
        self.drag_start = None
        self.drag_rect_id = None
        self.drag_move = None

        self._build_ui()
        self._render_composite()

    def _get_ocr(self):
        if not HAS_OCR:
            return None
        if self.ocr_engine is None:
            self.ocr_engine = RapidOCR()
        return self.ocr_engine

    def _current_doc(self) -> dict | None:
        if 0 <= self.active_doc_idx < len(self.docs):
            return self.docs[self.active_doc_idx]
        return None

    def _build_ui(self):
        toolbar = ttk.Frame(self.root, padding=(10, 8))
        toolbar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(toolbar, text="打开图片(可多选)...", command=self.open_images).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(toolbar, text="关闭当前图", command=self.close_current_image).pack(side=tk.LEFT, padx=(0, 10))

        self.btn_auto_ocr = ttk.Button(toolbar, text="✨ 一键识别全部文字", command=self.auto_recognize_all)
        self.btn_auto_ocr.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Button(toolbar, text="手动框选编辑", command=lambda: self.set_mode("draw")).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(toolbar, text="吸管取色", command=lambda: self.set_mode("eyedropper")).pack(side=tk.LEFT, padx=(0, 10))

        self.btn_compare = ttk.Button(toolbar, text="按住对比原图")
        self.btn_compare.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_compare.bind("<ButtonPress-1>", self._start_compare)
        self.btn_compare.bind("<ButtonRelease-1>", self._end_compare)

        ttk.Button(toolbar, text="适应窗口", command=self._fit_zoom).pack(side=tk.LEFT, padx=(6, 0))

        ttk.Button(toolbar, text="批量导出全部...", command=self.export_all_images).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(toolbar, text="导出当前图片...", command=self.export_current_image).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(toolbar, text="📋 复制图片", command=self.copy_current_image).pack(side=tk.RIGHT)

        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True)

        doc_panel = ttk.Frame(main_pane, padding=(8, 10), width=190)
        main_pane.add(doc_panel, weight=0)
        ttk.Label(doc_panel, text="已打开图片列表", font=("Microsoft YaHei", 9, "bold")).pack(anchor=tk.W, pady=(0, 6))
        self.doc_listbox = tk.Listbox(doc_panel, width=22, exportselection=False)
        self.doc_listbox.pack(fill=tk.BOTH, expand=True)
        self.doc_listbox.bind("<<ListboxSelect>>", self._on_doc_select)

        canvas_frame = ttk.Frame(main_pane)
        main_pane.add(canvas_frame, weight=3)

        self.canvas = tk.Canvas(canvas_frame, bg="#e2e8f0", cursor="crosshair", highlightthickness=0)
        v_scroll = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        h_scroll = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        v_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        h_scroll.pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.canvas.bind("<ButtonPress-1>", self._on_canvas_down)
        self.canvas.bind("<B1-Motion>", self._on_canvas_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_up)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)

        panel = ttk.Frame(main_pane, padding=14, width=340)
        main_pane.add(panel, weight=1)

        ttk.Label(panel, text="文字与原色编辑", font=("Microsoft YaHei", 11, "bold")).pack(anchor=tk.W, pady=(0, 8))

        color_frame = ttk.LabelFrame(panel, text="字体颜色 (自动匹配原图)", padding=10)
        color_frame.pack(fill=tk.X, pady=(0, 10))

        row_c = ttk.Frame(color_frame)
        row_c.pack(fill=tk.X)
        self.color_swatch = tk.Label(row_c, text="  ", bg="#000000", width=4, relief=tk.SOLID, borderwidth=1)
        self.color_swatch.pack(side=tk.LEFT, padx=(0, 8))
        self.var_hex = tk.StringVar(value="-")
        ttk.Label(row_c, textvariable=self.var_hex, font=("Consolas", 10)).pack(side=tk.LEFT)
        ttk.Button(row_c, text="选色", command=self.choose_color, width=6).pack(side=tk.RIGHT)
        ttk.Button(row_c, text="恢复原色", command=self.reset_extracted_color, width=8).pack(side=tk.RIGHT, padx=(0, 4))

        self.lbl_bg_info = ttk.Label(color_frame, text="识别背景色: -", font=("Microsoft YaHei", 8))
        self.lbl_bg_info.pack(anchor=tk.W, pady=(6, 0))

        ttk.Label(panel, text="文字内容 (仅改部分字时会自动保留其余原图像素):").pack(anchor=tk.W)
        self.txt_content = tk.Text(panel, height=3, font=("Microsoft YaHei", 10))
        self.txt_content.pack(fill=tk.X, pady=(4, 10))
        self.txt_content.bind("<KeyRelease>", self._on_text_change)

        font_row = ttk.Frame(panel)
        font_row.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(font_row, text="字体:").pack(side=tk.LEFT)
        self.var_font = tk.StringVar(value=next(iter(self.fonts_map.keys())))
        cmb_font = ttk.Combobox(
            font_row,
            textvariable=self.var_font,
            values=list(self.fonts_map.keys()),
            state="readonly",
            width=18,
        )
        cmb_font.pack(side=tk.LEFT, padx=(6, 8), fill=tk.X, expand=True)
        cmb_font.bind("<<ComboboxSelected>>", lambda e: self._apply_panel_changes(override=True))

        ttk.Label(font_row, text="字号:").pack(side=tk.LEFT)
        self.var_size = tk.IntVar(value=24)
        spin_size = ttk.Spinbox(
            font_row, from_=8, to=260, textvariable=self.var_size, width=5,
            command=lambda: self._apply_panel_changes(override=True),
        )
        spin_size.pack(side=tk.LEFT, padx=(4, 0))
        spin_size.bind("<Return>", lambda e: self._apply_panel_changes(override=True))

        align_row = ttk.Frame(panel)
        align_row.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(align_row, text="对齐:").pack(side=tk.LEFT)
        self.var_align = tk.StringVar(value="left")
        for val, label in [("left", "左"), ("center", "中"), ("right", "右")]:
            ttk.Radiobutton(
                align_row, text=label, value=val, variable=self.var_align,
                command=lambda: self._apply_panel_changes(override=True),
            ).pack(side=tk.LEFT, padx=4)

        ttk.Label(align_row, text="字间距:").pack(side=tk.LEFT, padx=(10, 0))
        self.var_spacing = tk.DoubleVar(value=0.0)
        spin_sp = ttk.Spinbox(
            align_row, from_=-5.0, to=25.0, increment=0.5, textvariable=self.var_spacing, width=5,
            command=lambda: self._apply_panel_changes(override=True),
        )
        spin_sp.pack(side=tk.LEFT, padx=(4, 0))
        spin_sp.bind("<Return>", lambda e: self._apply_panel_changes(override=True))

        erase_row = ttk.Frame(panel)
        erase_row.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(erase_row, text="擦除模式:").pack(side=tk.LEFT)
        self.var_erase = tk.StringVar(value="smart")
        cmb_erase = ttk.Combobox(
            erase_row,
            textvariable=self.var_erase,
            values=["smart", "solid", "none"],
            state="readonly",
            width=12,
        )
        cmb_erase.pack(side=tk.LEFT, padx=6)
        cmb_erase.bind("<<ComboboxSelected>>", lambda e: self._apply_panel_changes(override=False))

        ttk.Label(erase_row, text="扩展:").pack(side=tk.LEFT)
        self.var_pad = tk.IntVar(value=2)
        ttk.Spinbox(
            erase_row, from_=0, to=12, textvariable=self.var_pad, width=4,
            command=lambda: self._apply_panel_changes(override=False),
        ).pack(side=tk.LEFT, padx=4)

        ttk.Label(panel, text="当前图片文字框列表:", font=("Microsoft YaHei", 9, "bold")).pack(anchor=tk.W, pady=(6, 4))
        self.listbox = tk.Listbox(panel, height=9, exportselection=False)
        self.listbox.pack(fill=tk.BOTH, expand=True)
        self.listbox.bind("<<ListboxSelect>>", self._on_list_select)

        self.status_var = tk.StringVar(value="请点击左上角「打开图片(可多选)...」导入一张或多张图片开始编辑。")
        ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 4)).pack(
            side=tk.BOTTOM, fill=tk.X
        )

        self.root.bind("<Control-c>", self._on_ctrl_c)
        self.root.bind("<Control-v>", self._on_ctrl_v)


    def _on_mousewheel(self, event):
        doc = self._current_doc()
        if not doc:
            return
        factor = 1.1 if event.delta > 0 else 0.9
        doc["zoom"] = max(0.2, min(4.0, doc["zoom"] * factor))
        self._render_composite()

    def _on_ctrl_v(self, _event):
        if self.root.focus_get() == self.txt_content:
            return
        try:
            clip = ImageGrab.grabclipboard()
        except Exception:
            clip = None
        if isinstance(clip, Image.Image):
            img = clip.convert("RGB")
            self.docs.append({
                "name": f"剪贴板图片_{len(self.docs) + 1}.png",
                "path": "",
                "src_img": img,
                "composed_img": img.copy(),
                "layers": [],
                "selected_idx": -1,
                "zoom": 1.0,
            })
            self.active_doc_idx = len(self.docs) - 1
            self._sync_doc_list()
            self._fit_zoom()
            self._sync_panel()
            self._render_composite()
            self.status_var.set("已从剪贴板粘贴图片，正在自动识别文字...")
            self.auto_recognize_all()
        elif isinstance(clip, list) and clip:
            added = 0
            for p in clip:
                if os.path.isfile(p):
                    try:
                        img = Image.open(p).convert("RGB")
                        self.docs.append({
                            "name": os.path.basename(p),
                            "path": p,
                            "src_img": img,
                            "composed_img": img.copy(),
                            "layers": [],
                            "selected_idx": -1,
                            "zoom": 1.0,
                        })
                        added += 1
                    except Exception:
                        pass
            if added:
                self.active_doc_idx = len(self.docs) - added
                self._sync_doc_list()
                self._fit_zoom()
                self._sync_panel()
                self._render_composite()
                self.auto_recognize_all()

    def _on_ctrl_c(self, _event):
        if self.root.focus_get() == self.txt_content:
            return
        self.copy_current_image()

    def copy_current_image(self):
        doc = self._current_doc()
        if not doc:
            messagebox.showinfo("提示", "请先打开图片。")
            return
        self.is_comparing = False
        self._render_composite()
        ok = copy_image_to_clipboard(doc["composed_img"])
        if ok:
            self.status_var.set(f"已复制「{doc['name']}」到剪贴板，可直接 Ctrl+V 粘贴使用！")
        else:
            messagebox.showwarning("复制失败", "当前系统环境不支持直接写入图片剪贴板，请使用「导出图片...」。")

    def open_images(self):
        paths = filedialog.askopenfilenames(
            title="选择要编辑的图片（可按住 Ctrl 或 Shift 多选）",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")],
        )
        if not paths:
            return

        added = 0
        for p in paths:
            try:
                img = Image.open(p).convert("RGB")
                self.docs.append({
                    "name": os.path.basename(p),
                    "path": p,
                    "src_img": img,
                    "composed_img": img.copy(),
                    "layers": [],
                    "selected_idx": -1,
                    "zoom": 1.0,
                })
                added += 1
            except Exception as exc:
                messagebox.showerror("打开失败", f"无法读取 {os.path.basename(p)}：{exc}")

        if added > 0:
            self.active_doc_idx = len(self.docs) - added
            self._sync_doc_list()
            self._fit_zoom()
            self._sync_panel()
            self._render_composite()
            self.status_var.set(f"已导入 {added} 张图片，正在识别当前图片文字...")
            self.auto_recognize_all()

    def close_current_image(self):
        if not (0 <= self.active_doc_idx < len(self.docs)):
            return
        self.docs.pop(self.active_doc_idx)
        if not self.docs:
            self.active_doc_idx = -1
        else:
            self.active_doc_idx = min(self.active_doc_idx, len(self.docs) - 1)
        self._sync_doc_list()
        self._fit_zoom()
        self._sync_panel()
        self._render_composite()

    def _sync_doc_list(self):
        self.doc_listbox.delete(0, tk.END)
        for i, d in enumerate(self.docs):
            self.doc_listbox.insert(tk.END, f"{i + 1}. {d['name']}")
        if 0 <= self.active_doc_idx < len(self.docs):
            self.doc_listbox.selection_set(self.active_doc_idx)

    def _on_doc_select(self, _event):
        sel = self.doc_listbox.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx == self.active_doc_idx:
            return
        self.active_doc_idx = idx
        self._fit_zoom()
        self._sync_panel()
        self._render_composite()
        doc = self._current_doc()
        if doc:
            self.status_var.set(f"已切换到：{doc['name']} ({doc['src_img'].width}×{doc['src_img'].height})")

    def auto_recognize_all(self):
        doc = self._current_doc()
        if not doc or self.is_scanning:
            return
        self.is_scanning = True
        self.btn_auto_ocr.config(state=tk.DISABLED)
        self.status_var.set("正在自动识别文字并匹配字体、字号与原图颜色，请稍候...")

        target_doc = doc
        fallback_font = self.var_font.get()

        def worker():
            new_layers = []
            used_ocr = False
            try:
                ocr = self._get_ocr()
                if ocr is not None:
                    used_ocr = True
                    arr = np.asarray(target_doc["src_img"].convert("RGB"))
                    result, _ = ocr(arr)
                    if result:
                        for item in result:
                            pts, text = item[0], str(item[1])
                            xs = [p[0] for p in pts]
                            ys = [p[1] for p in pts]
                            box = (
                                max(0, int(min(xs)) - 2),
                                max(0, int(min(ys)) - 2),
                                min(target_doc["src_img"].width, int(max(xs)) + 2),
                                min(target_doc["src_img"].height, int(max(ys)) + 2),
                            )
                            info = analyze_text_region(
                                target_doc["src_img"], box, self.fonts_map, text, fallback_font
                            )
                            new_layers.append({
                                "box": info["tight_box"],
                                "erase_box": box,
                                "text": text,
                                "orig_text": text,
                                "color": info["fg_hex"],
                                "extracted_color": info["fg_hex"],
                                "extracted_bg": info["bg_hex"],
                                "font_name": info["font_name"],
                                "font_size": info["font_size"],
                                "align": "left",
                                "erase_mode": "smart",
                                "pad": 2,
                                "dirty": False,
                                "manual_override": False,
                            })
                else:
                    boxes = detect_text_boxes_fallback(target_doc["src_img"])
                    for box in boxes:
                        info = analyze_text_region(
                            target_doc["src_img"], box, self.fonts_map, "", fallback_font
                        )
                        new_layers.append({
                            "box": info["tight_box"],
                            "erase_box": box,
                            "text": "请在此修改文字",
                            "orig_text": "",
                            "color": info["fg_hex"],
                            "extracted_color": info["fg_hex"],
                            "extracted_bg": info["bg_hex"],
                            "font_name": info["font_name"],
                            "font_size": info["font_size"],
                            "align": "left",
                            "erase_mode": "smart",
                            "pad": 2,
                            "dirty": False,
                            "manual_override": False,
                        })
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("识别出错", str(exc)))

            def finish():
                self.is_scanning = False
                self.btn_auto_ocr.config(state=tk.NORMAL)
                if new_layers:
                    target_doc["layers"] = new_layers
                    target_doc["selected_idx"] = 0
                    if self._current_doc() is target_doc:
                        self._sync_panel()
                        self._render_composite()
                    mode_tip = "字体、字号与原色" if used_ocr else "文字区域与原色"
                    self.status_var.set(f"已识别 {len(new_layers)} 处文字（已自动匹配{mode_tip}），点击任意框即可修改！")
                else:
                    self.status_var.set("未检测到明显文字，请用鼠标在文字上手动框选。")

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def set_mode(self, mode: str):
        self.mode = mode
        if mode == "draw":
            self.canvas.config(cursor="crosshair")
            self.status_var.set("手动框选模式：按住鼠标左键框选需要修改的那几个字或整行文字。")
        else:
            self.canvas.config(cursor="tcross")
            self.status_var.set("吸管模式：点击图片任意位置提取该像素颜色。")


    def export_all_images(self):
        if not self.docs:
            messagebox.showinfo("提示", "请先打开至少一张图片。")
            return
        folder = filedialog.askdirectory(title="选择批量导出文件夹")
        if not folder:
            return
        count = 0
        for doc in self.docs:
            composed = self._compose_doc_image(doc)
            doc["composed_img"] = composed
            stem, _ext = os.path.splitext(doc["name"])
            out_path = os.path.join(folder, f"{stem}_edited.png")
            composed.save(out_path)
            count += 1
        self.status_var.set(f"已批量导出 {count} 张图片到：{folder}")
        messagebox.showinfo("批量导出完成", f"已成功导出 {count} 张图片到：\n{folder}")

    def export_current_image(self):
        doc = self._current_doc()
        if not doc:
            messagebox.showinfo("提示", "请先打开图片。")
            return
        path = filedialog.asksaveasfilename(
            title="导出编辑后的图片",
            initialfile=f"edited_{doc['name']}",
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg")],
        )
        if not path:
            return
        try:
            self.is_comparing = False
            self._render_composite()
            doc["composed_img"].save(path)
            self.status_var.set(f"已导出：{path}")
            messagebox.showinfo("导出成功", f"图片已保存至：\n{path}")
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))

    def _fit_zoom(self):
        doc = self._current_doc()
        if not doc:
            return
        self.root.update_idletasks()
        cw = max(400, self.canvas.winfo_width() - 24)
        ch = max(320, self.canvas.winfo_height() - 24)
        src = doc["src_img"]
        doc["zoom"] = min(1.0, cw / src.width, ch / src.height)
        self._render_composite()

    def _canvas_to_img(self, cx: float, cy: float) -> tuple[int, int]:
        doc = self._current_doc()
        if not doc:
            return (0, 0)
        z = doc["zoom"]
        src = doc["src_img"]
        ix = int(self.canvas.canvasx(cx) / z)
        iy = int(self.canvas.canvasy(cy) / z)
        return (
            max(0, min(src.width, ix)),
            max(0, min(src.height, iy)),
        )

    def _on_canvas_down(self, event):
        doc = self._current_doc()
        if not doc:
            return
        ix, iy = self._canvas_to_img(event.x, event.y)
        src = doc["src_img"]

        if self.mode == "eyedropper":
            px = min(src.width - 1, ix)
            py = min(src.height - 1, iy)
            r, g, b = src.getpixel((px, py))
            hex_c = rgb_to_hex(r, g, b)
            idx = doc["selected_idx"]
            if 0 <= idx < len(doc["layers"]):
                doc["layers"][idx]["color"] = hex_c
                doc["layers"][idx]["dirty"] = True
                doc["layers"][idx]["manual_override"] = True
                self._sync_panel()
                self._render_composite()
            self.set_mode("draw")
            self.status_var.set(f"吸管取色成功：{hex_c.upper()}")
            return

        for idx in range(len(doc["layers"]) - 1, -1, -1):
            bx1, by1, bx2, by2 = doc["layers"][idx]["box"]
            if bx1 - 4 <= ix <= bx2 + 4 and by1 - 4 <= iy <= by2 + 4:
                doc["selected_idx"] = idx
                self.drag_move = {
                    "idx": idx,
                    "start_ix": ix,
                    "start_iy": iy,
                    "orig_box": tuple(doc["layers"][idx]["box"]),
                }
                self._sync_panel()
                self._render_composite()
                self.txt_content.focus_set()
                return

        self.drag_start = (ix, iy)
        sx, sy = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        self.drag_rect_id = self.canvas.create_rectangle(sx, sy, sx, sy, outline="#2563eb", width=2, dash=(4, 2))

    def _on_canvas_move(self, event):
        doc = self._current_doc()
        if not doc:
            return
        if self.drag_move is not None:
            ix, iy = self._canvas_to_img(event.x, event.y)
            dx = ix - self.drag_move["start_ix"]
            dy = iy - self.drag_move["start_iy"]
            ox1, oy1, ox2, oy2 = self.drag_move["orig_box"]
            bw, bh = ox2 - ox1, oy2 - oy1
            nx1 = max(0, min(doc["src_img"].width - bw, ox1 + dx))
            ny1 = max(0, min(doc["src_img"].height - bh, oy1 + dy))
            l = doc["layers"][self.drag_move["idx"]]
            l["box"] = (nx1, ny1, nx1 + bw, ny1 + bh)
            l["dirty"] = True
            l["moved"] = True
            self._render_composite()
            return
        if not self.drag_start or not self.drag_rect_id:
            return
        z = doc["zoom"]
        x0 = self.drag_start[0] * z
        y0 = self.drag_start[1] * z
        x1 = self.canvas.canvasx(event.x)
        y1 = self.canvas.canvasy(event.y)
        self.canvas.coords(self.drag_rect_id, x0, y0, x1, y1)

    def _on_canvas_up(self, event):
        doc = self._current_doc()
        if self.drag_move is not None:
            self.drag_move = None
            return
        if not doc or not self.drag_start:
            return
        ix, iy = self._canvas_to_img(event.x, event.y)
        x1, x2 = sorted([self.drag_start[0], ix])
        y1, y2 = sorted([self.drag_start[1], iy])
        self.drag_start = None
        if self.drag_rect_id:
            self.canvas.delete(self.drag_rect_id)
            self.drag_rect_id = None

        if (x2 - x1) < 12 or (y2 - y1) < 10:
            return

        recognized_text = "修改后的文字"
        try:
            ocr = self._get_ocr()
            if ocr is not None:
                crop_arr = np.asarray(doc["src_img"].crop((x1, y1, x2, y2)).convert("RGB"))
                res, _ = ocr(crop_arr)
                if res:
                    recognized_text = " ".join(item[1] for item in res)
        except Exception:
            pass

        info = analyze_text_region(
            doc["src_img"], (x1, y1, x2, y2), self.fonts_map, recognized_text, self.var_font.get()
        )

        layer = {
            "box": info["tight_box"],
            "erase_box": (x1, y1, x2, y2),
            "text": recognized_text,
            "orig_text": recognized_text,
            "color": info["fg_hex"],
            "extracted_color": info["fg_hex"],
            "extracted_bg": info["bg_hex"],
            "font_name": info["font_name"],
            "font_size": info["font_size"],
            "align": "left",
            "erase_mode": "smart",
            "pad": 2,
            "dirty": False,
            "manual_override": False,
        }
        doc["layers"].append(layer)
        doc["selected_idx"] = len(doc["layers"]) - 1
        self._sync_panel()
        self._render_composite()
        self.txt_content.focus_set()
        self.status_var.set(
            f"已自动匹配：{info['font_name']} · {info['font_size']}px · {info['fg_hex'].upper()}"
        )

    def _start_compare(self, _event):
        self.is_comparing = True
        self._render_composite()

    def _end_compare(self, _event):
        self.is_comparing = False
        self._render_composite()

    def _sync_panel(self):
        self.listbox.delete(0, tk.END)
        doc = self._current_doc()
        if not doc:
            self.color_swatch.config(bg="#000000")
            self.var_hex.set("-")
            self.lbl_bg_info.config(text="识别背景色: -")
            self.txt_content.delete("1.0", tk.END)
            return

        for l in doc["layers"]:
            self.listbox.insert(tk.END, f"[{l['color'].upper()}] {l['text'][:20]}")

        idx = doc["selected_idx"]
        if 0 <= idx < len(doc["layers"]):
            self.listbox.selection_set(idx)
            l = doc["layers"][idx]
            self.color_swatch.config(bg=l["color"])
            self.var_hex.set(l["color"].upper())
            self.lbl_bg_info.config(text=f"识别背景色: {l['extracted_bg'].upper()}")
            self.txt_content.delete("1.0", tk.END)
            self.txt_content.insert("1.0", l["text"])
            self.var_font.set(l["font_name"])
            self.var_size.set(l["font_size"])
            self.var_align.set(l["align"])
            self.var_spacing.set(l.get("letter_spacing", 0.0))
            self.var_erase.set(l["erase_mode"])
            self.var_pad.set(l["pad"])
        else:
            self.color_swatch.config(bg="#000000")
            self.var_hex.set("-")
            self.lbl_bg_info.config(text="识别背景色: -")
            self.txt_content.delete("1.0", tk.END)

    def _on_text_change(self, _event):
        doc = self._current_doc()
        if not doc:
            return
        idx = doc["selected_idx"]
        if not (0 <= idx < len(doc["layers"])):
            return
        l = doc["layers"][idx]
        l["text"] = self.txt_content.get("1.0", "end-1c")
        l["dirty"] = l["text"] != l.get("orig_text", "")
        self._render_composite()

    def _apply_panel_changes(self, override: bool = False):
        doc = self._current_doc()
        if not doc:
            return
        idx = doc["selected_idx"]
        if not (0 <= idx < len(doc["layers"])):
            return
        l = doc["layers"][idx]
        l["font_name"] = self.var_font.get()
        try:
            l["font_size"] = max(8, min(260, int(self.var_size.get())))
        except Exception:
            pass
        l["align"] = self.var_align.get()
        try:
            l["letter_spacing"] = max(-5.0, min(25.0, float(self.var_spacing.get())))
        except Exception:
            pass
        l["erase_mode"] = self.var_erase.get()
        try:
            l["pad"] = max(0, min(12, int(self.var_pad.get())))
        except Exception:
            pass
        l["dirty"] = True
        if override:
            l["manual_override"] = True
        self._render_composite()

    def choose_color(self):
        doc = self._current_doc()
        if not doc:
            return
        idx = doc["selected_idx"]
        if not (0 <= idx < len(doc["layers"])):
            return
        curr = doc["layers"][idx]["color"]
        res = colorchooser.askcolor(color=curr, title="选择字体颜色")
        if res and res[1]:
            doc["layers"][idx]["color"] = res[1]
            doc["layers"][idx]["dirty"] = True
            doc["layers"][idx]["manual_override"] = True
            self._sync_panel()
            self._render_composite()

    def reset_extracted_color(self):
        doc = self._current_doc()
        if not doc:
            return
        idx = doc["selected_idx"]
        if not (0 <= idx < len(doc["layers"])):
            return
        l = doc["layers"][idx]
        l["color"] = l["extracted_color"]
        l["manual_override"] = False
        self._sync_panel()
        self._render_composite()
        self.status_var.set(f"已恢复原图字体颜色 {l['extracted_color'].upper()}")

    def _on_list_select(self, _event):
        doc = self._current_doc()
        if not doc:
            return
        sel = self.listbox.curselection()
        if not sel:
            return
        doc["selected_idx"] = int(sel[0])
        self._sync_panel()
        self._render_composite()

    def _compose_doc_image(self, doc: dict) -> Image.Image:
        src = doc["src_img"]
        img = src.copy()
        for l in doc["layers"]:
            if not l.get("dirty", False):
                continue

            partial_res = render_partial_diff_if_possible(img, src, l, self.fonts_map)
            if partial_res is not None:
                img = partial_res
                continue

            e_box = l.get("erase_box", l["box"])
            img = erase_region_smart(img, src, e_box, l["pad"], l["erase_mode"], l["extracted_bg"])
            text = l["text"].strip()
            if text:
                draw = ImageDraw.Draw(img)
                fpath = self.fonts_map.get(l["font_name"], "")
                try:
                    font = ImageFont.truetype(fpath, l["font_size"]) if fpath else ImageFont.load_default()
                except Exception:
                    font = ImageFont.load_default()

                x1, y1, x2, y2 = l["box"]
                orig_ref = (l.get("orig_text") or text).strip()
                if "\n" not in text and "\n" not in orig_ref:
                    try:
                        orig_bb = font.getbbox(orig_ref, anchor="ls")
                        baseline_y = y1 - orig_bb[1]
                        sp = l.get("letter_spacing", 0.0)
                        if l["align"] == "center":
                            draw_text_line_anchored(draw, (x1 + x2) / 2, baseline_y, text, l["color"], font, "center", sp)
                        elif l["align"] == "right":
                            draw_text_line_anchored(draw, x2, baseline_y, text, l["color"], font, "right", sp)
                        else:
                            tx = x1 - orig_bb[0]
                            draw_text_line_anchored(draw, tx, baseline_y, text, l["color"], font, "left", sp)
                    except Exception:
                        bbox = draw.textbbox((0, 0), text, font=font)
                        ty = y1 - bbox[1]
                        tx = x1 - bbox[0]
                        draw.text((tx, ty), text, fill=l["color"], font=font)
                else:
                    bbox = draw.multiline_textbbox((0, 0), text, font=font)
                    orig_bb = draw.multiline_textbbox((0, 0), orig_ref, font=font)
                    ty = y1 - orig_bb[1]
                    tw = bbox[2] - bbox[0]
                    if l["align"] == "center":
                        tx = x1 + (x2 - x1 - tw) / 2 - bbox[0]
                    elif l["align"] == "right":
                        tx = x2 - tw - bbox[0]
                    else:
                        tx = x1 - bbox[0]
                    draw.multiline_text((tx, ty), text, fill=l["color"], font=font, align=l["align"])
        return img

    def _render_composite(self):
        doc = self._current_doc()
        self.canvas.delete("all")
        if not doc:
            self.canvas.create_text(
                420,
                260,
                text="请点击左上角「打开图片(可多选)...」导入图片开始编辑",
                fill="#475569",
                font=("Microsoft YaHei", 13),
            )
            return

        if self.is_comparing:
            doc["composed_img"] = doc["src_img"].copy()
        else:
            doc["composed_img"] = self._compose_doc_image(doc)

        z = doc["zoom"]
        disp_w = max(1, int(doc["composed_img"].width * z))
        disp_h = max(1, int(doc["composed_img"].height * z))
        disp_img = doc["composed_img"].resize((disp_w, disp_h), Image.Resampling.LANCZOS)
        self.tk_img = ImageTk.PhotoImage(disp_img)

        self.canvas.config(scrollregion=(0, 0, disp_w, disp_h))
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img)

        if not self.is_comparing:
            for idx, l in enumerate(doc["layers"]):
                x1, y1, x2, y2 = [c * z for c in l["box"]]
                is_sel = idx == doc["selected_idx"]
                self.canvas.create_rectangle(
                    x1,
                    y1,
                    x2,
                    y2,
                    outline="#2563eb" if is_sel else "#38bdf8",
                    width=2 if is_sel else 1,
                    dash=() if is_sel else (4, 3),
                )


def main():
    root = tk.Tk()
    ImageTextEditorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()