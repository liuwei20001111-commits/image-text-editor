import os
import sys
import ctypes
import threading
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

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


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(r))):02x}{max(0, min(255, int(g))):02x}{max(0, min(255, int(b))):02x}"


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    s = hex_str.lstrip("#")
    if len(s) != 6:
        return (0, 0, 0)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def find_windows_fonts() -> dict[str, str]:
    """Locate common Chinese & English fonts on Windows (with fallback)."""
    candidates = {
        "微软雅黑 (Microsoft YaHei)": [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\msyhbd.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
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
        "Arial / 无衬线": [
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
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


def analyze_text_region(src_img: Image.Image, box: tuple[int, int, int, int]) -> dict:
    """
    Analyze a bounding box (x1, y1, x2, y2) on src_img:
    1. Estimate background color from 2px perimeter.
    2. Separate foreground text pixels via perceptual distance + Otsu threshold.
    3. Extract exact original font color from the median of top 50% core pixels.
    4. Estimate font size from tight foreground bounding height.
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

    est_size = max(14, int(h * 0.65))
    if fg_count >= 4:
        fg_rgb = arr[fg_mask]
        fg_dist = dist[fg_mask]
        order = np.argsort(-fg_dist)
        core_n = max(4, int(np.ceil(fg_count * 0.5)))
        core_rgb = fg_rgb[order[:core_n]]
        est_fg = np.median(core_rgb, axis=0)

        ys = np.where(fg_mask)[0]
        tight_h = max(10, int(np.max(ys) - np.min(ys) + 1))
        est_size = max(12, min(220, int(round(tight_h * 0.88))))
    else:
        max_idx = np.unravel_index(np.argmax(dist), dist.shape)
        est_fg = arr[max_idx]

    return {
        "fg_hex": rgb_to_hex(est_fg[0], est_fg[1], est_fg[2]),
        "bg_hex": rgb_to_hex(est_bg[0], est_bg[1], est_bg[2]),
        "font_size": est_size,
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

    left = src_arr[y1:y2, sx1, :][:, None, :]
    right = src_arr[y1:y2, sx2, :][:, None, :]
    top = src_arr[sy1, x1:x2, :][None, :, :]
    bottom = src_arr[sy2, x1:x2, :][None, :, :]

    w_l = 1.0 / (u + 0.08)
    w_r = 1.0 / (1.0 - u + 0.08)
    w_t = 1.0 / (v + 0.08)
    w_b = 1.0 / (1.0 - v + 0.08)
    w_sum = w_l + w_r + w_t + w_b

    patch = (left * w_l + right * w_r + top * w_t + bottom * w_b) / w_sum
    patch_img = Image.fromarray(np.clip(patch, 0, 255).astype(np.uint8), mode="RGB")
    out.paste(patch_img, (x1, y1))
    return out


def create_sample_image() -> Image.Image:
    """Create a built-in colorful sample poster so users can test immediately."""
    w, h = 880, 540
    img = Image.new("RGB", (w, h), "#0f172a")
    draw = ImageDraw.Draw(img)

    for y in range(h):
        t = y / h
        r = int(15 + t * 15)
        g = int(23 + t * 18)
        b = int(42 + t * 17)
        draw.line([(0, y), (w, y)], fill=(r, g, b))

    fonts = find_windows_fonts()
    font_path = next(iter(fonts.values()))

    def load_f(sz):
        if font_path:
            try:
                return ImageFont.truetype(font_path, sz)
            except Exception:
                pass
        return ImageFont.load_default()

    draw.text((60, 75), "2026 夏季新品发布会", fill="#fbbf24", font=load_f(42))
    draw.text((60, 140), "智能提取原图字体颜色 · Windows 桌面版", fill="#38bdf8", font=load_f(24))

    draw.rounded_rectangle([60, 210, 820, 470], radius=18, fill="#fef3c7")
    draw.text((95, 245), "限时早鸟优惠：立减 ¥300", fill="#065f46", font=load_f(32))
    draw.text((95, 308), "活动时间：2026年6月18日 - 6月30日", fill="#334155", font=load_f(22))

    draw.rounded_rectangle([95, 370, 315, 426], radius=12, fill="#e11d48")
    draw.text((135, 384), "立即预约体验", fill="#ffffff", font=load_f(22))
    return img


class ImageTextEditorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("原色图文字编辑器 (Windows 桌面版)")
        self.root.geometry("1200x780")
        self.root.minsize(920, 620)

        self.fonts_map = find_windows_fonts()
        self.src_img: Image.Image = create_sample_image()
        self.composed_img: Image.Image = self.src_img.copy()
        self.tk_img = None
        self.ocr_engine = None
        self.is_scanning = False

        self.layers: list[dict] = []
        self.selected_idx: int = -1
        self.mode: str = "draw"
        self.is_comparing: bool = False
        self.zoom: float = 1.0

        self.drag_start = None
        self.drag_rect_id = None

        self._build_ui()
        self._fit_zoom()
        self._render_composite()

    def _get_ocr(self):
        if not HAS_OCR:
            return None
        if self.ocr_engine is None:
            self.ocr_engine = RapidOCR()
        return self.ocr_engine

    def _build_ui(self):
        toolbar = ttk.Frame(self.root, padding=(10, 8))
        toolbar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(toolbar, text="打开图片...", command=self.open_image).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(toolbar, text="示例图", command=self.reset_sample).pack(side=tk.LEFT, padx=(0, 10))

        self.btn_auto_ocr = ttk.Button(toolbar, text="✨ 一键识别全部文字", command=self.auto_recognize_all)
        self.btn_auto_ocr.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Button(toolbar, text="手动框选编辑", command=lambda: self.set_mode("draw")).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(toolbar, text="吸管取色", command=lambda: self.set_mode("eyedropper")).pack(side=tk.LEFT, padx=(0, 10))

        self.btn_compare = ttk.Button(toolbar, text="按住对比原图")
        self.btn_compare.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_compare.bind("<ButtonPress-1>", self._start_compare)
        self.btn_compare.bind("<ButtonRelease-1>", self._end_compare)

        ttk.Button(toolbar, text="适应窗口", command=self._fit_zoom).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(toolbar, text="导出图片...", command=self.export_image).pack(side=tk.RIGHT)

        main_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pane.pack(fill=tk.BOTH, expand=True)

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

        panel = ttk.Frame(main_pane, padding=14, width=340)
        main_pane.add(panel, weight=1)

        ttk.Label(panel, text="文字与原色编辑", font=("Microsoft YaHei", 11, "bold")).pack(anchor=tk.W, pady=(0, 8))

        color_frame = ttk.LabelFrame(panel, text="字体颜色 (自动匹配原图)", padding=10)
        color_frame.pack(fill=tk.X, pady=(0, 10))

        row_c = ttk.Frame(color_frame)
        row_c.pack(fill=tk.X)
        self.color_swatch = tk.Label(row_c, text="  ", bg="#000000", width=4, relief=tk.SOLID, borderwidth=1)
        self.color_swatch.pack(side=tk.LEFT, padx=(0, 8))
        self.var_hex = tk.StringVar(value="#000000")
        ttk.Label(row_c, textvariable=self.var_hex, font=("Consolas", 10)).pack(side=tk.LEFT)
        ttk.Button(row_c, text="选色", command=self.choose_color, width=6).pack(side=tk.RIGHT)
        ttk.Button(row_c, text="恢复原色", command=self.reset_extracted_color, width=8).pack(side=tk.RIGHT, padx=(0, 4))

        self.lbl_bg_info = ttk.Label(color_frame, text="识别背景色: -", font=("Microsoft YaHei", 8))
        self.lbl_bg_info.pack(anchor=tk.W, pady=(6, 0))

        ttk.Label(panel, text="文字内容 (点击图片上的框即可直接修改):").pack(anchor=tk.W)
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
        cmb_font.bind("<<ComboboxSelected>>", lambda e: self._apply_panel_changes())

        ttk.Label(font_row, text="字号:").pack(side=tk.LEFT)
        self.var_size = tk.IntVar(value=28)
        spin_size = ttk.Spinbox(font_row, from_=8, to=260, textvariable=self.var_size, width=5, command=self._apply_panel_changes)
        spin_size.pack(side=tk.LEFT, padx=(4, 0))
        spin_size.bind("<Return>", lambda e: self._apply_panel_changes())

        align_row = ttk.Frame(panel)
        align_row.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(align_row, text="对齐:").pack(side=tk.LEFT)
        self.var_align = tk.StringVar(value="center")
        for val, label in [("left", "左"), ("center", "中"), ("right", "右")]:
            ttk.Radiobutton(
                align_row, text=label, value=val, variable=self.var_align, command=self._apply_panel_changes
            ).pack(side=tk.LEFT, padx=4)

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
        cmb_erase.bind("<<ComboboxSelected>>", lambda e: self._apply_panel_changes())

        ttk.Label(erase_row, text="扩展:").pack(side=tk.LEFT)
        self.var_pad = tk.IntVar(value=2)
        ttk.Spinbox(erase_row, from_=0, to=12, textvariable=self.var_pad, width=4, command=self._apply_panel_changes).pack(
            side=tk.LEFT, padx=4
        )

        ttk.Label(panel, text="已识别文字框列表:", font=("Microsoft YaHei", 9, "bold")).pack(anchor=tk.W, pady=(6, 4))
        self.listbox = tk.Listbox(panel, height=8)
        self.listbox.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.listbox.bind("<<ListboxSelect>>", self._on_list_select)

        ttk.Button(panel, text="删除选中文字框", command=self.delete_selected).pack(fill=tk.X)

        self.status_var = tk.StringVar(value="提示：点击「一键识别全部文字」自动将图中文字转为可编辑文字框，或直接鼠标框选。")
        ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 4)).pack(
            side=tk.BOTTOM, fill=tk.X
        )

    def auto_recognize_all(self):
        if self.is_scanning:
            return
        self.is_scanning = True
        self.btn_auto_ocr.config(state=tk.DISABLED)
        self.status_var.set("正在自动识别图片中的文字区域并提取原图字体颜色，请稍候...")

        def worker():
            new_layers = []
            used_ocr = False
            try:
                ocr = self._get_ocr()
                if ocr is not None:
                    used_ocr = True
                    arr = np.asarray(self.src_img.convert("RGB"))
                    result, _ = ocr(arr)
                    if result:
                        for item in result:
                            pts, text, _score = item[0], item[1], item[2]
                            xs = [p[0] for p in pts]
                            ys = [p[1] for p in pts]
                            box = (
                                max(0, int(min(xs)) - 3),
                                max(0, int(min(ys)) - 3),
                                min(self.src_img.width, int(max(xs)) + 3),
                                min(self.src_img.height, int(max(ys)) + 3),
                            )
                            info = analyze_text_region(self.src_img, box)
                            new_layers.append({
                                "box": box,
                                "text": str(text),
                                "orig_text": str(text),
                                "color": info["fg_hex"],
                                "extracted_color": info["fg_hex"],
                                "extracted_bg": info["bg_hex"],
                                "font_name": self.var_font.get(),
                                "font_size": info["font_size"],
                                "align": "left",
                                "erase_mode": "smart",
                                "pad": 2,
                                "dirty": False,
                            })
                else:
                    boxes = detect_text_boxes_fallback(self.src_img)
                    for box in boxes:
                        info = analyze_text_region(self.src_img, box)
                        new_layers.append({
                            "box": box,
                            "text": "请在此修改文字",
                            "orig_text": "",
                            "color": info["fg_hex"],
                            "extracted_color": info["fg_hex"],
                            "extracted_bg": info["bg_hex"],
                            "font_name": self.var_font.get(),
                            "font_size": info["font_size"],
                            "align": "center",
                            "erase_mode": "smart",
                            "pad": 2,
                            "dirty": False,
                        })
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("识别出错", str(exc)))

            def finish():
                self.is_scanning = False
                self.btn_auto_ocr.config(state=tk.NORMAL)
                if new_layers:
                    self.layers = new_layers
                    self.selected_idx = 0
                    self._sync_panel()
                    self._render_composite()
                    mode_tip = "OCR 文字内容与原色" if used_ocr else "文字区域与原色"
                    self.status_var.set(f"已自动生成 {len(new_layers)} 个可编辑文字框（已提取{mode_tip}），点击任意框即可修改！")
                else:
                    self.status_var.set("未检测到明显文字，请使用鼠标在文字上手动框选。")

            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def set_mode(self, mode: str):
        self.mode = mode
        if mode == "draw":
            self.canvas.config(cursor="crosshair")
            self.status_var.set("手动框选模式：按住鼠标左键框选图片中的文字区域。")
        else:
            self.canvas.config(cursor="tcross")
            self.status_var.set("吸管模式：点击图片任意位置提取该像素颜色。")

    def open_image(self):
        path = filedialog.askopenfilename(
            title="选择要编辑的图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            self.src_img = Image.open(path).convert("RGB")
            self.layers.clear()
            self.selected_idx = -1
            self._fit_zoom()
            self._sync_panel()
            self._render_composite()
            self.status_var.set(f"已打开：{os.path.basename(path)}，正在自动识别文字...")
            self.auto_recognize_all()
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法读取图片：{exc}")

    def reset_sample(self):
        self.src_img = create_sample_image()
        self.layers.clear()
        self.selected_idx = -1
        self._fit_zoom()
        self._sync_panel()
        self._render_composite()
        self.status_var.set("已恢复内置示例图，可点击「一键识别全部文字」")

    def export_image(self):
        path = filedialog.asksaveasfilename(
            title="导出编辑后的图片",
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg")],
        )
        if not path:
            return
        try:
            self.is_comparing = False
            self._render_composite()
            self.composed_img.save(path)
            self.status_var.set(f"已导出：{path}")
            messagebox.showinfo("导出成功", f"图片已保存至：\n{path}")
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))

    def _fit_zoom(self):
        self.root.update_idletasks()
        cw = max(400, self.canvas.winfo_width() - 24)
        ch = max(320, self.canvas.winfo_height() - 24)
        self.zoom = min(1.0, cw / self.src_img.width, ch / self.src_img.height)
        self._render_composite()

    def _canvas_to_img(self, cx: float, cy: float) -> tuple[int, int]:
        ix = int(self.canvas.canvasx(cx) / self.zoom)
        iy = int(self.canvas.canvasy(cy) / self.zoom)
        return (
            max(0, min(self.src_img.width, ix)),
            max(0, min(self.src_img.height, iy)),
        )

    def _on_canvas_down(self, event):
        ix, iy = self._canvas_to_img(event.x, event.y)
        if self.mode == "eyedropper":
            px = min(self.src_img.width - 1, ix)
            py = min(self.src_img.height - 1, iy)
            r, g, b = self.src_img.getpixel((px, py))
            hex_c = rgb_to_hex(r, g, b)
            if 0 <= self.selected_idx < len(self.layers):
                self.layers[self.selected_idx]["color"] = hex_c
                self.layers[self.selected_idx]["dirty"] = True
                self._sync_panel()
                self._render_composite()
            self.set_mode("draw")
            self.status_var.set(f"吸管取色成功：{hex_c.upper()}")
            return

        for idx in range(len(self.layers) - 1, -1, -1):
            bx1, by1, bx2, by2 = self.layers[idx]["box"]
            if bx1 <= ix <= bx2 and by1 <= iy <= by2:
                self.selected_idx = idx
                self._sync_panel()
                self._render_composite()
                self.txt_content.focus_set()
                return

        self.drag_start = (ix, iy)
        sx, sy = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        self.drag_rect_id = self.canvas.create_rectangle(sx, sy, sx, sy, outline="#2563eb", width=2, dash=(4, 2))

    def _on_canvas_move(self, event):
        if not self.drag_start or not self.drag_rect_id:
            return
        x0 = self.drag_start[0] * self.zoom
        y0 = self.drag_start[1] * self.zoom
        x1 = self.canvas.canvasx(event.x)
        y1 = self.canvas.canvasy(event.y)
        self.canvas.coords(self.drag_rect_id, x0, y0, x1, y1)

    def _on_canvas_up(self, event):
        if not self.drag_start:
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

        info = analyze_text_region(self.src_img, (x1, y1, x2, y2))
        recognized_text = "修改后的文字"
        try:
            ocr = self._get_ocr()
            if ocr is not None:
                crop_arr = np.asarray(self.src_img.crop((x1, y1, x2, y2)).convert("RGB"))
                res, _ = ocr(crop_arr)
                if res:
                    recognized_text = " ".join(item[1] for item in res)
        except Exception:
            pass

        layer = {
            "box": (x1, y1, x2, y2),
            "text": recognized_text,
            "orig_text": recognized_text,
            "color": info["fg_hex"],
            "extracted_color": info["fg_hex"],
            "extracted_bg": info["bg_hex"],
            "font_name": self.var_font.get(),
            "font_size": info["font_size"],
            "align": "center",
            "erase_mode": "smart",
            "pad": 2,
            "dirty": True,
        }
        self.layers.append(layer)
        self.selected_idx = len(self.layers) - 1
        self._sync_panel()
        self._render_composite()
        self.txt_content.focus_set()
        self.status_var.set(f"已提取原图字体颜色：{info['fg_hex'].upper()}")

    def _start_compare(self, _event):
        self.is_comparing = True
        self._render_composite()

    def _end_compare(self, _event):
        self.is_comparing = False
        self._render_composite()

    def _sync_panel(self):
        self.listbox.delete(0, tk.END)
        for l in self.layers:
            self.listbox.insert(tk.END, f"[{l['color'].upper()}] {l['text'][:20]}")
        if 0 <= self.selected_idx < len(self.layers):
            self.listbox.selection_set(self.selected_idx)
            l = self.layers[self.selected_idx]
            self.color_swatch.config(bg=l["color"])
            self.var_hex.set(l["color"].upper())
            self.lbl_bg_info.config(text=f"识别背景色: {l['extracted_bg'].upper()}")
            self.txt_content.delete("1.0", tk.END)
            self.txt_content.insert("1.0", l["text"])
            self.var_font.set(l["font_name"])
            self.var_size.set(l["font_size"])
            self.var_align.set(l["align"])
            self.var_erase.set(l["erase_mode"])
            self.var_pad.set(l["pad"])
        else:
            self.color_swatch.config(bg="#000000")
            self.var_hex.set("-")
            self.lbl_bg_info.config(text="识别背景色: -")
            self.txt_content.delete("1.0", tk.END)

    def _on_text_change(self, _event):
        if not (0 <= self.selected_idx < len(self.layers)):
            return
        l = self.layers[self.selected_idx]
        l["text"] = self.txt_content.get("1.0", "end-1c")
        l["dirty"] = True
        self._render_composite()

    def _apply_panel_changes(self):
        if not (0 <= self.selected_idx < len(self.layers)):
            return
        l = self.layers[self.selected_idx]
        l["font_name"] = self.var_font.get()
        try:
            l["font_size"] = max(8, min(260, int(self.var_size.get())))
        except Exception:
            pass
        l["align"] = self.var_align.get()
        l["erase_mode"] = self.var_erase.get()
        try:
            l["pad"] = max(0, min(12, int(self.var_pad.get())))
        except Exception:
            pass
        l["dirty"] = True
        self._render_composite()

    def choose_color(self):
        if not (0 <= self.selected_idx < len(self.layers)):
            return
        curr = self.layers[self.selected_idx]["color"]
        res = colorchooser.askcolor(color=curr, title="选择字体颜色")
        if res and res[1]:
            self.layers[self.selected_idx]["color"] = res[1]
            self.layers[self.selected_idx]["dirty"] = True
            self._sync_panel()
            self._render_composite()

    def reset_extracted_color(self):
        if not (0 <= self.selected_idx < len(self.layers)):
            return
        l = self.layers[self.selected_idx]
        l["color"] = l["extracted_color"]
        self._sync_panel()
        self._render_composite()
        self.status_var.set(f"已恢复原图字体颜色 {l['extracted_color'].upper()}")

    def _on_list_select(self, _event):
        sel = self.listbox.curselection()
        if not sel:
            return
        self.selected_idx = int(sel[0])
        self._sync_panel()
        self._render_composite()

    def delete_selected(self):
        if not (0 <= self.selected_idx < len(self.layers)):
            return
        self.layers.pop(self.selected_idx)
        self.selected_idx = len(self.layers) - 1
        self._sync_panel()
        self._render_composite()

    def _render_composite(self):
        if self.is_comparing:
            self.composed_img = self.src_img.copy()
        else:
            img = self.src_img.copy()
            for l in self.layers:
                # Only erase & re-draw once the user modifies this box (or manually drew it)
                if not l.get("dirty", True):
                    continue
                img = erase_region_smart(img, self.src_img, l["box"], l["pad"], l["erase_mode"], l["extracted_bg"])
                text = l["text"].strip()
                if text:
                    draw = ImageDraw.Draw(img)
                    fpath = self.fonts_map.get(l["font_name"], "")
                    try:
                        font = ImageFont.truetype(fpath, l["font_size"]) if fpath else ImageFont.load_default()
                    except Exception:
                        font = ImageFont.load_default()

                    x1, y1, x2, y2 = l["box"]
                    bbox = draw.multiline_textbbox((0, 0), text, font=font)
                    tw = bbox[2] - bbox[0]
                    th = bbox[3] - bbox[1]
                    ty = y1 + (y2 - y1 - th) / 2 - bbox[1]
                    if l["align"] == "center":
                        tx = x1 + (x2 - x1 - tw) / 2 - bbox[0]
                    elif l["align"] == "right":
                        tx = x2 - tw - 4 - bbox[0]
                    else:
                        tx = x1 + 4 - bbox[0]
                    draw.multiline_text((tx, ty), text, fill=l["color"], font=font, align=l["align"])
            self.composed_img = img

        disp_w = max(1, int(self.composed_img.width * self.zoom))
        disp_h = max(1, int(self.composed_img.height * self.zoom))
        disp_img = self.composed_img.resize((disp_w, disp_h), Image.Resampling.LANCZOS)
        self.tk_img = ImageTk.PhotoImage(disp_img)

        self.canvas.delete("all")
        self.canvas.config(scrollregion=(0, 0, disp_w, disp_h))
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_img)

        if not self.is_comparing:
            for idx, l in enumerate(self.layers):
                x1, y1, x2, y2 = [c * self.zoom for c in l["box"]]
                is_sel = idx == self.selected_idx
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
