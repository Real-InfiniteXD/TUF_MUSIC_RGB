import tkinter as tk
from tkinter import ttk, colorchooser, messagebox
import sys, threading, time, json, os, math, queue, colorsys, ctypes, copy, struct, zlib, webbrowser, subprocess
from ctypes import wintypes
import numpy as np
from TUF_Keyboard import TUFKeyboardController, PACKET_FORMATS, normalize_packet_format, is_windows_dynamic_lighting_enabled, disable_windows_dynamic_lighting

APP_VERSION = "6.2"
SUPPORT_URL = "https://buymeacoffee.com/infinitexd"
APP_NAME = "TUF Music RGB"
APP_TITLE = "TUF MUSIC RGB"
WATERMARK_TEXT = "INFINITE STUDIO"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_ICO_PATH = os.path.join(APP_DIR, "tuf_music_rgb.ico")
ICON_PNG_PATH = os.path.join(APP_DIR, "tuf_music_rgb.png")
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".tuf_music_rgb.json")
LEGACY_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".infinite_rgb.json")
MODEL_DIRS = [
    APP_DIR,
    os.path.join(os.path.expanduser("~"), ".tuf_music_rgb_models"),
]

try:
    import soundcard as sc
    AUDIO_AVAILABLE = True
except Exception:
    sc = None
    AUDIO_AVAILABLE = False

try:
    import onnxruntime as ort
    ORT_AVAILABLE = True
except Exception:
    ort = None
    ORT_AVAILABLE = False


def _is_process_elevated() -> bool:
    """Returns True if running with Administrator (High Integrity) privileges to bypass Windows UIPI."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _relaunch_as_admin(root_window=None, close_cb=None):
    """Relaunches TUF Music RGB with Administrator rights via UAC so Task Manager & admin apps trigger keypresses."""
    try:
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            pyw = exe[:-10] + "pythonw.exe"
            if os.path.isfile(pyw):
                exe = pyw
        script = os.path.abspath(__file__)
        params = f'"{script}"'
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, APP_DIR, 1)
        if int(ret) > 32 and callable(close_cb):
            close_cb()
    except Exception as e:
        if root_window is not None:
            messagebox.showerror("Elevation Failed", f"Could not elevate process: {e}")


def _ensure_app_icons(ico_path: str, png_path: str):
    if os.path.isfile(ico_path) and os.path.isfile(png_path):
        return

    def _render_rgba_np(size: int) -> np.ndarray:
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        cx = (size - 1) * 0.5
        cy = (size - 1) * 0.5
        dx = np.abs(xx - cx)
        dy = np.abs(yy - cy)
        hex_d = np.maximum(dx * 0.8660254 + dy * 0.5, dy)
        r_out = size * 0.46
        r_rim = size * 0.40
        r_cyan = size * 0.37

        rgba = np.zeros((size, size, 4), dtype=np.uint8)
        rgba[hex_d <= r_out] = (255, 30, 56, 255)
        rgba[hex_d <= r_rim] = (0, 229, 255, 220)
        rgba[hex_d <= r_cyan] = (12, 15, 24, 255)

        heights = [0.30, 0.54, 0.74, 0.48, 0.32]
        colors = [
            (255, 30, 56, 255),
            (255, 105, 40, 255),
            (0, 229, 255, 255),
            (184, 77, 255, 255),
            (255, 30, 56, 255),
        ]
        total_w = size * 0.50
        gap = max(1.0, size * 0.032)
        bw = (total_w - gap * 4.0) / 5.0
        sx = cx - total_w * 0.5
        by1 = cy + size * 0.24
        for idx, (hf, col) in enumerate(zip(heights, colors)):
            bx0 = sx + idx * (bw + gap)
            bx1 = bx0 + bw
            by0 = by1 - (size * 0.52 * hf)
            mask = (xx >= bx0) & (xx <= bx1) & (yy >= by0) & (yy <= by1)
            rgba[mask] = col
        return rgba

    try:
        im64 = _render_rgba_np(64)
        raw_rows = b"".join(b"\x00" + im64[r].tobytes() for r in range(64))

        def _png_chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0)
        png_bytes = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw_rows, 9)) + _png_chunk(b"IEND", b"")
        with open(png_path, "wb") as f:
            f.write(png_bytes)

        sizes = [16, 32, 48, 64]
        entries, blobs = [], []
        offset = 6 + 16 * len(sizes)
        for sz in sizes:
            rgba = _render_rgba_np(sz)
            bgra = rgba[:, :, [2, 1, 0, 3]][::-1, :, :].tobytes()
            and_stride = ((sz + 31) // 32) * 4
            and_mask = b"\x00" * (and_stride * sz)
            bih = struct.pack("<IIIHHIIIIII", 40, sz, sz * 2, 1, 32, 0, len(bgra) + len(and_mask), 0, 0, 0, 0)
            blob = bih + bgra + and_mask
            entries.append(struct.pack("<BBBBHHII", sz, sz, 0, 0, 1, 32, len(blob), offset))
            blobs.append(blob)
            offset += len(blob)

        with open(ico_path, "wb") as f:
            f.write(struct.pack("<HHH", 0, 1, len(sizes)))
            for e in entries:
                f.write(e)
            for b in blobs:
                f.write(b)
    except Exception:
        pass


VALID_MODES = [
    "Spectrum",
    "Screen Sync",
    "Reactive Keypress",
    "Keypress + Music Hybrid",
    "Breathing",
    "Smooth Gradient",
    "Static",
]

MODE_TABS = [
    ("Spectrum", "Music Sync", "Reacts in real time to beats, bass, or vocals"),
    ("Screen Sync", "Screen Sync", "Cinema ambient light matching screen color & scene brightness in real time"),
    ("Reactive Keypress", "Keypress", "Lights up while any key is held and fades smoothly on release"),
    ("Keypress + Music Hybrid", "Music + Keys", "Reacts to both live music and keystrokes together"),
    ("Breathing", "Breathing", "Smooth pulsing glow between your two chosen colors"),
    ("Smooth Gradient", "Gradient", "Continuous color wave shifting between two colors"),
    ("Static", "Static Color", "Solid single color across your entire keyboard"),
]

SCREEN_REGIONS = [
    "Full Screen (Letterbox-Safe)",
    "Center Cinema Focus (Movies / Games)",
    "Outer Edge Ambilight (Perimeter)",
]

SCREEN_COLOR_MODES = [
    "Dominant Color (Perceptual OKLab Match)",
    "Average Scene Color (Natural Ambient)",
    "Vivid Accent Pop (High Saturation)",
]

DEFAULT_MODE_SETTINGS = {
    "Spectrum": {
        "primary": "#000000",
        "secondary": "#ff1e38",
        "react_to": "Beat 1: Kick / Low Punch (45-160 Hz)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "sensitivity": 1.35,
        "noise_gate": 0.12,
        "smoothing": 38,
        "speed": 76,
        "brightness": 100,
        "custom_lo_hz": 120.0,
        "custom_hi_hz": 450.0,
        "custom_trig_mode": "Transient Beat (Onset)",
        "ai_enabled": False,
    },
    "Screen Sync": {
        "screen_region": "Full Screen (Letterbox-Safe)",
        "screen_color_mode": "Dominant Color (Perceptual OKLab Match)",
        "screen_vibrancy": 1.15,
        "screen_bright_resp": 85,
        "smoothing": 68,
        "screen_dark_floor": 0,
        "screen_led_cal": True,
        "brightness": 100,
    },
    "Reactive Keypress": {
        "primary": "#000000",
        "secondary": "#00e5ff",
        "key_flash_ms": 280.0,
        "brightness": 100,
    },
    "Keypress + Music Hybrid": {
        "primary": "#00101a",
        "secondary": "#b84dff",
        "react_to": "Beat 1: Kick / Low Punch (45-160 Hz)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "key_flash_ms": 220.0,
        "sensitivity": 1.35,
        "noise_gate": 0.12,
        "smoothing": 36,
        "speed": 76,
        "brightness": 100,
        "custom_lo_hz": 120.0,
        "custom_hi_hz": 450.0,
        "custom_trig_mode": "Transient Beat (Onset)",
        "ai_enabled": False,
    },
    "Breathing": {
        "primary": "#000000",
        "secondary": "#00e676",
        "speed": 45,
        "brightness": 95,
    },
    "Smooth Gradient": {
        "primary": "#ff1e38",
        "secondary": "#00e5ff",
        "speed": 55,
        "brightness": 100,
    },
    "Static": {
        "primary": "#ff1e38",
        "brightness": 100,
    },
}

REACT_TARGETS = [
    "Bass (Pure Sub & Bassline 30-115 Hz)",
    "Beat 1: Kick / Low Punch (45-160 Hz)",
    "Beat 2: Snare / Clap / Mid Hit (220-1.5 kHz)",
    "Beat 3: Hi-Hat / Cymbal / Crisp (2.2-10 kHz)",
    "Beats: All Beats (Beat 1 + 2 + 3)",
    "Voice (Commentary + Vocals — Beat-Locked)",
    "Custom Band (User Hz Window)",
    "All Sound (Balanced Mix)",
]

CUSTOM_TRIGGER_MODES = [
    "Transient Beat (Onset)",
    "Sustained Energy",
]

KB_STYLE_MODES = [
    "Vibrant Blend (Primary → Secondary)",
    "Dual Punch (Dim Primary → Bright Secondary)",
    "Pulse Brightness (Dark → Peak Color)",
]

QUICK_COLOR_SWATCHES = [
    ("TUF Red", "#ff1e38"),
    ("Cyber Cyan", "#00e5ff"),
    ("TUF Gold", "#ffb300"),
    ("Neon Violet", "#b84dff"),
    ("Emerald", "#00e676"),
    ("Pure White", "#ffffff"),
    ("Blackout", "#000000"),
]

BG_APP = "#08090d"
BG_HEADER = "#0d0f17"
BG_CARD = "#11141f"
BG_PANEL_ALT = "#161a28"
BG_INPUT = "#1b2030"
BORDER_SUBTLE = "#262c40"
BORDER_ACCENT = "#3a425e"

TEXT_PRIMARY = "#f4f6fb"
TEXT_SECONDARY = "#9aa3bd"
TEXT_MUTED = "#5f6882"

ACCENT_RED = "#ff1e38"
ACCENT_RED_DARK = "#8f1120"
ACCENT_RED_GLOW = "#ff475d"
CYBER_CYAN = "#00e5ff"
SOLAR_AMBER = "#ffb300"
NEON_PURPLE = "#b84dff"
TACTICAL_GREEN = "#00e676"

BUILT_IN_PROFILES = {
    "TUF Crimson Pulse (Music Beats)": {
        "primary": "#000000",
        "secondary": "#ff1e38",
        "mode": "Spectrum",
        "react_to": "Beat 1: Kick / Low Punch (45-160 Hz)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "sensitivity": 1.35,
        "noise_gate": 0.12,
        "smoothing": 38,
        "speed": 76,
        "brightness": 100,
    },
    "Cinema Ambient (Adaptive Brightness + Blackout)": {
        "mode": "Screen Sync",
        "screen_region": "Full Screen (Letterbox-Safe)",
        "screen_color_mode": "Dominant Color (Perceptual OKLab Match)",
        "screen_vibrancy": 1.15,
        "screen_bright_resp": 85,
        "smoothing": 68,
        "screen_dark_floor": 0,
        "screen_led_cal": True,
        "brightness": 100,
    },
    "Anime & Gaming Vivid Ambilight": {
        "mode": "Screen Sync",
        "screen_region": "Center Cinema Focus (Movies / Games)",
        "screen_color_mode": "Vivid Accent Pop (High Saturation)",
        "screen_vibrancy": 1.50,
        "screen_bright_resp": 90,
        "smoothing": 50,
        "screen_dark_floor": 0,
        "screen_led_cal": True,
        "brightness": 100,
    },
    "Tactical Type (Hold + Smooth Fade)": {
        "primary": "#000000",
        "secondary": "#00e5ff",
        "mode": "Reactive Keypress",
        "key_flash_ms": 280,
        "brightness": 100,
    },
    "Gamer Hybrid (Music + Keys)": {
        "primary": "#00101a",
        "secondary": "#b84dff",
        "mode": "Keypress + Music Hybrid",
        "react_to": "Beat 1: Kick / Low Punch (45-160 Hz)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "key_flash_ms": 220,
        "sensitivity": 1.35,
        "noise_gate": 0.12,
        "smoothing": 36,
        "speed": 76,
        "brightness": 100,
    },
    "EDM Drop (Sub-Bass 30-115 Hz)": {
        "primary": "#000000",
        "secondary": "#ffb300",
        "mode": "Spectrum",
        "react_to": "Bass (Pure Sub & Bassline 30-115 Hz)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "sensitivity": 1.40,
        "noise_gate": 0.14,
        "smoothing": 42,
        "speed": 74,
        "brightness": 100,
    },
    "Commentary / Streamer Voice": {
        "primary": "#001a26",
        "secondary": "#00e5ff",
        "mode": "Spectrum",
        "react_to": "Voice (Commentary + Vocals — Beat-Locked)",
        "kb_style": "Vibrant Blend (Primary → Secondary)",
        "sensitivity": 1.30,
        "noise_gate": 0.10,
        "smoothing": 44,
        "speed": 70,
        "brightness": 100,
    },
    "TUF Cyber Gradient": {
        "primary": "#ff1e38",
        "secondary": "#00e5ff",
        "mode": "Smooth Gradient",
        "speed": 55,
        "brightness": 100,
    },
    "Calm Emerald Breathing": {
        "primary": "#000000",
        "secondary": "#00e676",
        "mode": "Breathing",
        "speed": 45,
        "brightness": 95,
    },
    "Solid TUF Crimson": {
        "primary": "#ff1e38",
        "mode": "Static",
        "brightness": 100,
    },
}


# ---------------------------------------------------------------------------
# Perceptual OKLab Color Space + Adaptive Brightness Cinema Color Engine
# ---------------------------------------------------------------------------
class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _srgb_to_oklab_scalar(r8: int, g8: int, b8: int) -> tuple[float, float, float]:
    """Converts 8-bit sRGB (0..255) to perceptual OKLab (L, a, b) for uniform spring interpolation."""
    lr = (max(0.0, min(255.0, float(r8))) / 255.0) ** 2.2
    lg = (max(0.0, min(255.0, float(g8))) / 255.0) ** 2.2
    lb = (max(0.0, min(255.0, float(b8))) / 255.0) ** 2.2

    l_cone = 0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb
    m_cone = 0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb
    s_cone = 0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb

    l_c = math.copysign(abs(l_cone) ** (1.0 / 3.0), l_cone)
    m_c = math.copysign(abs(m_cone) ** (1.0 / 3.0), m_cone)
    s_c = math.copysign(abs(s_cone) ** (1.0 / 3.0), s_cone)

    L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    b = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c
    return (L, a, b)


def _oklab_to_srgb_scalar(L: float, a: float, b: float, max_k: float = 1.0) -> tuple[int, int, int]:
    """Converts perceptual OKLab (L, a, b) back to 8-bit sRGB scaled by max_k."""
    l_c = L + 0.3963377774 * a + 0.2158037573 * b
    m_c = L - 0.1055613458 * a - 0.0638541728 * b
    s_c = L - 0.0894841775 * a - 1.2914855480 * b

    l_cone = l_c * l_c * l_c
    m_cone = m_c * m_c * m_c
    s_cone = s_c * s_c * s_c

    lr = +4.0767416621 * l_cone - 3.3077115913 * m_cone + 0.2309699292 * s_cone
    lg = -1.2684380046 * l_cone + 2.6097574011 * m_cone - 0.3413193965 * s_cone
    lb = -0.0041960863 * l_cone - 0.7034186147 * m_cone + 1.7076147010 * s_cone

    sr = (max(0.0, min(1.0, lr)) ** (1.0 / 2.2)) * 255.0 * max_k
    sg = (max(0.0, min(1.0, lg)) ** (1.0 / 2.2)) * 255.0 * max_k
    sb = (max(0.0, min(1.0, lb)) ** (1.0 / 2.2)) * 255.0 * max_k
    return (
        int(round(max(0.0, min(255.0, sr)))),
        int(round(max(0.0, min(255.0, sg)))),
        int(round(max(0.0, min(255.0, sb)))),
    )


def calibrate_tuf_led_rgb(rgb: tuple[int, int, int], enabled: bool = True) -> tuple[int, int, int]:
    """
    Compensates for ASUS TUF laptop SMD RGB LED spectral response:
      - Balances green (0.82) & blue (0.88) on mixed hues so yellows, oranges, purples,
        and whites match your IPS display instead of skewing green/cyan, while keeping pure
        primary red, green, and blue at 100% output.
    """
    r, g, b = rgb
    if not enabled or (r == 0 and g == 0 and b == 0):
        return (r, g, b)

    rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
    max_c = max(rf, gf, bf)
    if max_c <= 0.0:
        return (0, 0, 0)

    other_sum = (rf + gf + bf) - max_c
    mix_factor = min(1.0, other_sum / max(1e-5, max_c))

    g_gain = 1.0 - 0.18 * mix_factor
    b_gain = 1.0 - 0.12 * mix_factor

    ro = int(round(min(255.0, max(0.0, rf * 255.0))))
    go = int(round(min(255.0, max(0.0, gf * g_gain * 255.0))))
    bo = int(round(min(255.0, max(0.0, bf * b_gain * 255.0))))
    return (ro, go, bo)


def extract_cinema_color_from_rgb(
    rgb_grid: np.ndarray,
    region: str = "Full Screen (Letterbox-Safe)",
    color_mode: str = "Dominant Color (Perceptual OKLab Match)",
    vibrancy: float = 1.15,
    dark_floor: float = 0.0,
    brightness_response: float = 0.85,
) -> tuple[int, int, int]:
    """
    Perceptual OKLab Cinema Color & Adaptive Screen Brightness Extractor:
      1. Crops region (Full Screen, Center 70% Cinema Focus, or Outer Edge Ambilight).
      2. Detects black/dark screens (`max(R,G,B) <= 0.055`):
         - If < 4% of pixels are lit (black screen, fade-to-black, dark desktop + cursor),
           returns `(0, 0, 0)` (LEDs OFF) when `dark_floor == 0`.
      3. Computes **Adaptive Screen Brightness** from actual scene luminance & color energy
         (`brightness_response` in `[0.0 .. 1.0]`):
         - Bright daylight / white / explosion scenes -> ~100% keyboard brightness.
         - Dim / moody / night scenes -> proportionally dimmed keyboard brightness (with
           perceptual LED gamma curve so low brightness looks smooth, not overly bright).
      4. Extracts the winning hue cluster in **perceptual OKLab space** with 48 hue bins
         (`7.5°` resolution) so colors match your screen with studio accuracy.
    """
    arr = np.asarray(rgb_grid, dtype=np.float32)
    if arr.max() > 1.001:
        arr = arr / 255.0

    h, w, _ = arr.shape
    if region.startswith("Center") and h >= 6 and w >= 6:
        y0, y1 = int(h * 0.15), int(h * 0.85)
        x0, x1 = int(w * 0.15), int(w * 0.85)
        sub = arr[y0:y1, x0:x1]
    elif region.startswith("Outer") and h >= 6 and w >= 6:
        mask_edge = np.ones((h, w), dtype=bool)
        mask_edge[int(h * 0.22):int(h * 0.78), int(w * 0.22):int(w * 0.78)] = False
        sub = arr[mask_edge]
    else:
        sub = arr

    flat = sub.reshape(-1, 3)
    total_px = flat.shape[0]
    if total_px == 0:
        return (0, 0, 0)

    r, g, b = flat[:, 0], flat[:, 1], flat[:, 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    delta = maxc - minc

    # Filter out black letterbox bars & near-black pixels (<= 14/255)
    active = maxc > 0.055
    active_count = int(np.count_nonzero(active))
    active_ratio = active_count / float(total_px)

    # When screen turns black (or >96% black with just a cursor/spinner), turn LEDs completely OFF
    if active_ratio < 0.04 or active_count < 6:
        if dark_floor <= 0.001:
            return (0, 0, 0)
        v_byte = int(round(min(1.0, dark_floor) * 255.0))
        return (v_byte, v_byte, v_byte)

    r_a = r[active]
    g_a = g[active]
    b_a = b[active]
    v_a = maxc[active]
    d_a = delta[active]
    s_a = np.where(v_a > 1e-6, d_a / v_a, 0.0)

    # Convert active pixels to Linear RGB (gamma 2.2) and OKLab
    lin_r = np.power(np.clip(r_a, 0.0, 1.0), 2.2)
    lin_g = np.power(np.clip(g_a, 0.0, 1.0), 2.2)
    lin_b = np.power(np.clip(b_a, 0.0, 1.0), 2.2)

    l_cone = 0.4122214708 * lin_r + 0.5363325363 * lin_g + 0.0514459929 * lin_b
    m_cone = 0.2119034982 * lin_r + 0.6806995451 * lin_g + 0.1073969566 * lin_b
    s_cone = 0.0883024619 * lin_r + 0.2817188376 * lin_g + 0.6299787005 * lin_b

    l_c = np.cbrt(np.maximum(0.0, l_cone))
    m_c = np.cbrt(np.maximum(0.0, m_cone))
    s_c = np.cbrt(np.maximum(0.0, s_cone))

    ok_L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    ok_a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    ok_b = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c
    ok_C = np.sqrt(ok_a * ok_a + ok_b * ok_b)

    # Measure true scene intensity across the full frame:
    # Combine perceptual lightness (ok_L), saturated color energy (ok_C * 2.3), and peak channel energy
    # so bright vivid blues/reds reach full brightness while dim/night scenes dim proportionally!
    pixel_energy = np.maximum(np.maximum(ok_L * 1.05, ok_C * 2.35), v_a * 0.92)
    active_energy = float(np.percentile(pixel_energy, 75))
    area_factor = min(1.0, (active_ratio / 0.30) ** 0.70)
    raw_scene_brightness = min(1.0, active_energy * area_factor)
    # Perceptual LED gamma curve: keeps bright scenes near 100% while dimming dark/moody scenes smoothly
    perceptual_scene_brightness = raw_scene_brightness ** 1.25

    def _apply_adaptive_brightness(r_srgb: float, g_srgb: float, b_srgb: float) -> tuple[int, int, int]:
        bh, bs, bv = colorsys.rgb_to_hsv(
            max(0.0, min(1.0, r_srgb)),
            max(0.0, min(1.0, g_srgb)),
            max(0.0, min(1.0, b_srgb)),
        )
        bs = min(1.0, bs * vibrancy)
        # Blend between full color peak (bv) and scene-adaptive brightness based on brightness_response
        resp = max(0.0, min(1.0, brightness_response))
        adaptive_v = (1.0 - resp) * bv + resp * perceptual_scene_brightness
        final_v = max(dark_floor, min(1.0, adaptive_v))
        ro, go, bo = colorsys.hsv_to_rgb(bh, bs, final_v)
        return (int(round(ro * 255)), int(round(go * 255)), int(round(bo * 255)))

    # Mode 1: Average Scene Color (Perceptual OKLab Luma-Weighted Average)
    if color_mode.startswith("Average"):
        w_pix = 0.25 + 0.75 * ok_L
        w_sum = float(np.sum(w_pix)) + 1e-8
        mL = float(np.sum(ok_L * w_pix)) / w_sum
        ma = float(np.sum(ok_a * w_pix)) / w_sum
        mb = float(np.sum(ok_b * w_pix)) / w_sum
        ro, go, bo = _oklab_to_srgb_scalar(mL, ma, mb, 1.0)
        return _apply_adaptive_brightness(ro / 255.0, go / 255.0, bo / 255.0)

    # Check if scene is predominantly neutral gray/white (e.g. text document / clean UI)
    chromatic = (s_a > 0.15) & (ok_C > 0.032)
    chrom_ratio = float(np.count_nonzero(chromatic)) / float(len(s_a))
    if chrom_ratio < 0.14 and not color_mode.startswith("Vivid"):
        w_pix = 0.25 + 0.75 * ok_L
        w_sum = float(np.sum(w_pix)) + 1e-8
        mL = float(np.sum(ok_L * w_pix)) / w_sum
        ma = float(np.sum(ok_a * w_pix)) / w_sum
        mb = float(np.sum(ok_b * w_pix)) / w_sum
        ro, go, bo = _oklab_to_srgb_scalar(mL, ma, mb, 1.0)
        return _apply_adaptive_brightness(ro / 255.0, go / 255.0, bo / 255.0)

    # 48-bin (7.5° per bin) Perceptual OKLab Hue Voting
    hue_rad = np.arctan2(ok_b, ok_a)  # [-pi, pi]
    hue_norm = (hue_rad / (2.0 * math.pi)) % 1.0
    n_bins = 48
    bin_idx = np.minimum(n_bins - 1, (hue_norm * n_bins).astype(np.int32))

    if color_mode.startswith("Vivid"):
        weights = (ok_C ** 2.2) * (ok_L ** 0.85)
    else:
        # "Dominant Color (Perceptual OKLab Match)": balances true screen area with perceptual chroma
        weights = (0.20 + 0.80 * ok_L) * (0.015 + (ok_C ** 1.25))

    hist = np.bincount(bin_idx, weights=weights, minlength=n_bins)
    win_bin = int(np.argmax(hist))

    # Circular 3-bin neighborhood (+/- 11.25 degrees) averaged in perceptual OKLab
    neighbor_bins = {(win_bin - 1) % n_bins, win_bin, (win_bin + 1) % n_bins}
    sel_mask = np.isin(bin_idx, list(neighbor_bins)) & (ok_C > 0.025)
    if not np.any(sel_mask):
        sel_mask = (bin_idx == win_bin)

    sel_w = weights[sel_mask] + 1e-6
    w_tot = float(np.sum(sel_w))
    mL = float(np.sum(ok_L[sel_mask] * sel_w)) / w_tot
    ma = float(np.sum(ok_a[sel_mask] * sel_w)) / w_tot
    mb = float(np.sum(ok_b[sel_mask] * sel_w)) / w_tot

    ro, go, bo = _oklab_to_srgb_scalar(mL, ma, mb, 1.0)
    return _apply_adaptive_brightness(ro / 255.0, go / 255.0, bo / 255.0)


class ScreenAmbientSampler:
    """
    DPI-aware Win32 Cinema Screen Sampler (64x36 HALFTONE area-averaged downsampling):
      1. Uses StretchBlt with HALFTONE mode (4) + SetBrushOrgEx so pixel blocks are
         hardware area-averaged rather than point-sampled.
      2. Automatically falls back to DWM PrintWindow(..., PW_RENDERFULLCONTENT=2) if
         Windows MPO / GPU hardware acceleration returns an all-black desktop BitBlt.
    """

    SAMPLE_W = 64
    SAMPLE_H = 36

    def __init__(self):
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        try:
            self._user32.SetProcessDPIAware()
        except Exception:
            pass

        self._user32.GetForegroundWindow.restype = wintypes.HWND
        self._user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self._user32.GetWindowRect.restype = wintypes.BOOL
        self._user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        self._user32.PrintWindow.restype = wintypes.BOOL
        self._user32.GetDC.argtypes = [wintypes.HWND]
        self._user32.GetDC.restype = wintypes.HDC
        self._user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self._user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        self._user32.GetSystemMetrics.restype = ctypes.c_int

        self._gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self._gdi32.CreateCompatibleDC.restype = wintypes.HDC
        self._gdi32.DeleteDC.argtypes = [wintypes.HDC]
        self._gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        self._gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        self._gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        self._gdi32.SelectObject.restype = wintypes.HGDIOBJ
        self._gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self._gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        self._gdi32.SetStretchBltMode.restype = ctypes.c_int
        self._gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.LPVOID]
        self._gdi32.SetBrushOrgEx.restype = wintypes.BOOL
        self._gdi32.StretchBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.DWORD
        ]
        self._gdi32.StretchBlt.restype = wintypes.BOOL
        self._gdi32.GetDIBits.argtypes = [
            wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
            wintypes.LPVOID, ctypes.POINTER(_BITMAPINFOHEADER), wintypes.UINT
        ]
        self._gdi32.GetDIBits.restype = ctypes.c_int

        self._bmi = _BITMAPINFOHEADER()
        self._bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        self._bmi.biWidth = self.SAMPLE_W
        self._bmi.biHeight = -self.SAMPLE_H
        self._bmi.biPlanes = 1
        self._bmi.biBitCount = 32
        self._bmi.biCompression = 0
        self._buf = ctypes.create_string_buffer(self.SAMPLE_W * self.SAMPLE_H * 4)

    def _capture_fg_dwm_fallback(self, hdc_screen, hdc_mem, hbmp) -> np.ndarray | None:
        hwnd_fg = self._user32.GetForegroundWindow()
        if not hwnd_fg:
            return None
        rc = wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd_fg, ctypes.byref(rc)):
            return None
        ww = rc.right - rc.left
        wh = rc.bottom - rc.top
        if ww < 64 or wh < 64:
            return None

        dc_win = self._gdi32.CreateCompatibleDC(hdc_screen)
        if not dc_win:
            return None
        bmp_win = self._gdi32.CreateCompatibleBitmap(hdc_screen, ww, wh)
        if not bmp_win:
            self._gdi32.DeleteDC(dc_win)
            return None

        old_w = self._gdi32.SelectObject(dc_win, bmp_win)
        try:
            if not self._user32.PrintWindow(hwnd_fg, dc_win, 2):
                return None
            self._gdi32.SetStretchBltMode(hdc_mem, 4)
            self._gdi32.SetBrushOrgEx(hdc_mem, 0, 0, None)
            self._gdi32.StretchBlt(
                hdc_mem, 0, 0, self.SAMPLE_W, self.SAMPLE_H,
                dc_win, 0, 0, ww, wh,
                0x00CC0020
            )
            rows = self._gdi32.GetDIBits(
                hdc_mem, hbmp, 0, self.SAMPLE_H,
                self._buf, ctypes.byref(self._bmi), 0
            )
            if rows <= 0:
                return None
            bgra = np.frombuffer(self._buf, dtype=np.uint8).reshape((self.SAMPLE_H, self.SAMPLE_W, 4))
            return bgra[:, :, [2, 1, 0]].copy()
        finally:
            if old_w:
                self._gdi32.SelectObject(dc_win, old_w)
            self._gdi32.DeleteObject(bmp_win)
            self._gdi32.DeleteDC(dc_win)

    def capture_dominant_rgb(
        self,
        region: str,
        color_mode: str,
        vibrancy: float,
        dark_floor: float,
        brightness_response: float = 0.85,
        led_calibrate: bool = True,
    ) -> tuple[bool, tuple[int, int, int], tuple[int, int, int], str]:
        hdc_screen = self._user32.GetDC(None)
        if not hdc_screen:
            return False, (0, 0, 0), (0, 0, 0), "Desktop DC unavailable"

        hdc_mem = None
        hbmp = None
        old_obj = None
        try:
            sw = self._user32.GetSystemMetrics(0)
            sh = self._user32.GetSystemMetrics(1)
            if sw <= 0 or sh <= 0:
                return False, (0, 0, 0), (0, 0, 0), "Invalid screen bounds"

            hdc_mem = self._gdi32.CreateCompatibleDC(hdc_screen)
            if not hdc_mem:
                return False, (0, 0, 0), (0, 0, 0), "CreateCompatibleDC failed"

            hbmp = self._gdi32.CreateCompatibleBitmap(hdc_screen, self.SAMPLE_W, self.SAMPLE_H)
            if not hbmp:
                return False, (0, 0, 0), (0, 0, 0), "CreateCompatibleBitmap failed"

            old_obj = self._gdi32.SelectObject(hdc_mem, hbmp)
            self._gdi32.SetStretchBltMode(hdc_mem, 4)
            self._gdi32.SetBrushOrgEx(hdc_mem, 0, 0, None)
            ok = self._gdi32.StretchBlt(
                hdc_mem, 0, 0, self.SAMPLE_W, self.SAMPLE_H,
                hdc_screen, 0, 0, sw, sh,
                0x40CC0020
            )
            if not ok:
                return False, (0, 0, 0), (0, 0, 0), "StretchBlt failed"

            rows = self._gdi32.GetDIBits(
                hdc_mem, hbmp, 0, self.SAMPLE_H,
                self._buf, ctypes.byref(self._bmi), 0
            )
            if rows <= 0:
                return False, (0, 0, 0), (0, 0, 0), "GetDIBits failed"

            bgra = np.frombuffer(self._buf, dtype=np.uint8).reshape((self.SAMPLE_H, self.SAMPLE_W, 4))
            rgb = bgra[:, :, [2, 1, 0]]
            tag = f"{sw}x{sh} Cinema Sync"

            if int(np.max(rgb)) < 8:
                fg_rgb = self._capture_fg_dwm_fallback(hdc_screen, hdc_mem, hbmp)
                if fg_rgb is not None and int(np.max(fg_rgb)) >= 8:
                    rgb = fg_rgb
                    tag = "DWM Window Sync"

            raw_dom = extract_cinema_color_from_rgb(
                rgb,
                region=region,
                color_mode=color_mode,
                vibrancy=vibrancy,
                dark_floor=dark_floor,
                brightness_response=brightness_response,
            )
            cal_dom = calibrate_tuf_led_rgb(raw_dom, enabled=led_calibrate)
            return True, raw_dom, cal_dom, tag
        except Exception as e:
            return False, (0, 0, 0), (0, 0, 0), f"Screen sync error: {str(e)[:40]}"
        finally:
            if hdc_mem and old_obj:
                self._gdi32.SelectObject(hdc_mem, old_obj)
            if hbmp:
                self._gdi32.DeleteObject(hbmp)
            if hdc_mem:
                self._gdi32.DeleteDC(hdc_mem)
            self._user32.ReleaseDC(None, hdc_screen)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class Win32SystemTray:
    WM_TRAY = 0x0400 + 42

    def __init__(self, ico_path: str, on_restore, on_toggle_audio, on_exit):
        self._ico_path = ico_path
        self._on_restore = on_restore
        self._on_toggle_audio = on_toggle_audio
        self._on_exit = on_exit
        self._alive = True
        self._hwnd = None
        self._nid = None
        self._wndproc_ref = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)

            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            hinst = kernel32.GetModuleHandleW(None)

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t

            user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
            user32.LoadImageW.restype = wintypes.HANDLE

            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.LoadIconW.restype = wintypes.HICON

            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT, wintypes.LPCWSTR]
            user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            user32.GetMessageW.restype = wintypes.BOOL

            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL

            WM_LBUTTONDBLCLK = 0x0203
            WM_RBUTTONUP = 0x0205

            def _wnd_proc(hwnd, msg, wparam, lparam):
                if msg == self.WM_TRAY:
                    ev = lparam & 0xFFFF
                    if ev == WM_LBUTTONDBLCLK:
                        self._on_restore()
                    elif ev == WM_RBUTTONUP:
                        menu = user32.CreatePopupMenu()
                        user32.AppendMenuW(menu, 0x0000, 1001, "Open TUF Music RGB")
                        user32.AppendMenuW(menu, 0x0000, 1002, "Toggle Music Sync")
                        user32.AppendMenuW(menu, 0x0800, 0, None)
                        user32.AppendMenuW(menu, 0x0000, 1003, "Exit TUF Music RGB")
                        pt = wintypes.POINT()
                        user32.GetCursorPos(ctypes.byref(pt))
                        user32.SetForegroundWindow(hwnd)
                        cmd = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)
                        user32.DestroyMenu(menu)
                        if cmd == 1001:
                            self._on_restore()
                        elif cmd == 1002:
                            self._on_toggle_audio()
                        elif cmd == 1003:
                            self._on_exit()
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            self._wndproc_ref = WNDPROC(_wnd_proc)

            cls_name = f"TUFMusicRGBTrayClass_{os.getpid()}"
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc_ref
            wc.hInstance = hinst
            wc.lpszClassName = cls_name

            user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
            user32.RegisterClassExW(ctypes.byref(wc))

            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
            ]
            user32.CreateWindowExW.restype = wintypes.HWND

            self._hwnd = user32.CreateWindowExW(0, cls_name, "TUFMusicRGBTray", 0, 0, 0, 0, 0, None, None, hinst, None)
            if not self._hwnd:
                return

            hicon = None
            if os.path.isfile(self._ico_path):
                hicon = user32.LoadImageW(None, self._ico_path, 1, 32, 32, 0x0010)
            if not hicon:
                hicon = user32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))

            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = 0x0001 | 0x0002 | 0x0004
            nid.uCallbackMessage = self.WM_TRAY
            nid.hIcon = hicon
            nid.szTip = "TUF Music RGB (Running in Background)"
            self._nid = nid
            shell32.Shell_NotifyIconW(0x00000000, ctypes.byref(nid))

            msg = wintypes.MSG()
            while self._alive:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            shell32.Shell_NotifyIconW(0x00000002, ctypes.byref(nid))
        except Exception:
            pass

    def stop(self):
        self._alive = False
        if self._hwnd:
            try:
                ctypes.windll.user32.PostMessageW(self._hwnd, 0x0012, 0, 0)
            except Exception:
                pass


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class GlobalKeyTapMonitor:
    def __init__(self, on_state_callback):
        self._on_state = on_state_callback
        self._alive = True
        self._hook_id = None
        self._hook_proc_ref = None
        self._thread_id = 0
        self._global_active = False
        self._backend_name = "STARTING..."
        self._held_lock = threading.Lock()
        self._held_vks: set[int] = set()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @property
    def backend_name(self) -> str:
        return self._backend_name

    @property
    def global_active(self) -> bool:
        return self._global_active

    @staticmethod
    def vk_to_label(vk: int) -> str:
        special = {
            0x08: "BACKSPACE", 0x09: "TAB", 0x0D: "ENTER", 0x10: "SHIFT", 0xA0: "L-SHIFT", 0xA1: "R-SHIFT",
            0x11: "CTRL", 0xA2: "L-CTRL", 0xA3: "R-CTRL", 0x12: "ALT", 0xA4: "L-ALT", 0xA5: "R-ALT",
            0x14: "CAPS", 0x1B: "ESC", 0x20: "SPACE", 0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN",
            0x2E: "DEL", 0x5B: "WIN", 0x5C: "R-WIN",
        }
        if vk in special:
            return special[vk]
        if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
            return chr(vk)
        if 0x70 <= vk <= 0x7B:
            return f"F{vk - 0x6F}"
        return f"KEY_0x{vk:02X}"

    def sync_hardware_held_state(self) -> bool:
        with self._held_lock:
            if not self._held_vks:
                return False
            try:
                user32 = ctypes.windll.user32
                still_down = {vk for vk in self._held_vks if (user32.GetAsyncKeyState(vk) & 0x8000)}
                if len(still_down) != len(self._held_vks):
                    self._held_vks = still_down
                return len(self._held_vks) > 0
            except Exception:
                return len(self._held_vks) > 0

    def _run(self):
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            self._thread_id = kernel32.GetCurrentThreadId()

            HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
            user32.SetWindowsHookExW.restype = wintypes.HHOOK

            user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t

            user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL

            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            user32.GetMessageW.restype = wintypes.BOOL

            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short

            WM_KEYDOWN = 0x0100
            WM_SYSKEYDOWN = 0x0104
            WM_KEYUP = 0x0101
            WM_SYSKEYUP = 0x0105

            def _ll_proc(nCode, wParam, lParam):
                if nCode == 0 and lParam:
                    kb = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                    vk = int(kb.vkCode)
                    if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        with self._held_lock:
                            is_new = vk not in self._held_vks
                            self._held_vks.add(vk)
                            any_held = True
                        self._on_state(any_held, self.vk_to_label(vk) if is_new else None, is_new)
                    elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                        with self._held_lock:
                            self._held_vks.discard(vk)
                            any_held = len(self._held_vks) > 0
                        self._on_state(any_held, None, False)
                return user32.CallNextHookEx(None, nCode, wParam, lParam)

            self._hook_proc_ref = HOOKPROC(_ll_proc)
            self._hook_id = user32.SetWindowsHookExW(13, self._hook_proc_ref, None, 0)

            if self._hook_id:
                self._global_active = True
                self._backend_name = "Global Key Monitor Active"
                msg = wintypes.MSG()
                while self._alive:
                    ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if ret <= 0:
                        break
                user32.UnhookWindowsHookEx(self._hook_id)
                self._hook_id = None
                return

            self._global_active = True
            self._backend_name = "Global Key Poll Active"
            vks = [vk for vk in range(0x08, 0xE0) if vk not in (0x0A, 0x0B, 0x0E, 0x0F, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40)]
            while self._alive:
                now_down = {vk for vk in vks if (user32.GetAsyncKeyState(vk) & 0x8000)}
                with self._held_lock:
                    newly_pressed = now_down - self._held_vks
                    changed = (now_down != self._held_vks)
                    self._held_vks = now_down
                if changed:
                    lbl = self.vk_to_label(next(iter(newly_pressed))) if newly_pressed else None
                    self._on_state(len(now_down) > 0, lbl, len(newly_pressed) > 0)
                time.sleep(0.008)
        except Exception:
            self._global_active = False
            self._backend_name = "App-Window Key Monitor"

    def stop(self):
        self._alive = False
        if self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass


class OptionalAIVocalEnhancer:
    def __init__(self):
        self._lock = threading.Lock()
        self._session = None
        self._input_name = None
        self._input_shape = None
        self._model_path = None
        self._status = "AI Off (Pure DSP — Ultra-Low CPU)"
        self._vocal_score = None
        self._beat_boost = None
        self._buf = np.zeros(48000, dtype=np.float32)
        self._last_infer = 0.0

    def find_model_file(self) -> str | None:
        for d in MODEL_DIRS:
            if not os.path.isdir(d):
                continue
            try:
                candidates = [
                    os.path.join(d, fn)
                    for fn in sorted(os.listdir(d))
                    if fn.lower().endswith(".onnx")
                ]
                for path in candidates:
                    if os.path.isfile(path):
                        return path
            except Exception:
                pass
        return None

    def get_state(self) -> tuple[str, float | None, float | None]:
        with self._lock:
            return self._status, self._vocal_score, self._beat_boost

    def push_samples(self, mono_samples: np.ndarray, enabled: bool):
        if not enabled:
            return
        n = len(mono_samples)
        if n <= 0:
            return
        with self._lock:
            if n >= len(self._buf):
                self._buf[:] = mono_samples[-len(self._buf):]
            else:
                self._buf[:-n] = self._buf[n:]
                self._buf[-n:] = mono_samples

    def ensure_loaded(self, enabled: bool) -> bool:
        if not enabled:
            with self._lock:
                self._session = None
                self._model_path = None
                self._vocal_score = None
                self._beat_boost = None
                self._status = "AI Off (Pure DSP — Ultra-Low CPU)"
            return False

        if not ORT_AVAILABLE:
            with self._lock:
                self._vocal_score = None
                self._beat_boost = None
                self._status = "AI Fallback: onnxruntime not installed (using DSP)"
            return False

        model_path = self.find_model_file()
        if not model_path:
            with self._lock:
                self._vocal_score = None
                self._beat_boost = None
                self._status = "AI Fallback: no .onnx model found (using DSP)"
            return False

        with self._lock:
            if self._session is not None and self._model_path == model_path:
                return True

        try:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            sess = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
            inp = sess.get_inputs()[0]
            with self._lock:
                self._session = sess
                self._input_name = inp.name
                self._input_shape = list(inp.shape) if inp.shape else []
                self._model_path = model_path
                self._status = f"AI Active: {os.path.basename(model_path)} (~12 Hz)"
            return True
        except Exception as e:
            with self._lock:
                self._session = None
                self._model_path = None
                self._vocal_score = None
                self._beat_boost = None
                self._status = f"AI Fallback: load error ({str(e)[:40]})"
            return False

    def _prepare_tensor(self, audio_1d: np.ndarray, shape: list) -> np.ndarray | None:
        rank = len(shape)
        if rank == 0 or rank == 1:
            target_len = shape[0] if (rank == 1 and isinstance(shape[0], int) and shape[0] > 0) else len(audio_1d)
            seg = audio_1d[-target_len:] if len(audio_1d) >= target_len else np.pad(audio_1d, (target_len - len(audio_1d), 0))
            return seg.astype(np.float32) if rank == 1 else seg.reshape(1, -1).astype(np.float32)

        if rank == 2:
            d0, d1 = shape[0], shape[1]
            if isinstance(d1, int) and d1 > 8:
                ch = d0 if (isinstance(d0, int) and 1 <= d0 <= 4) else 1
                seg = audio_1d[-d1:] if len(audio_1d) >= d1 else np.pad(audio_1d, (d1 - len(audio_1d), 0))
                return np.broadcast_to(seg.astype(np.float32), (ch, d1)).copy()
            return None

        if rank == 3:
            d1, d2 = shape[1], shape[2]
            if isinstance(d2, int) and d2 >= 256:
                ch = d1 if (isinstance(d1, int) and 1 <= d1 <= 4) else 1
                seg = audio_1d[-d2:] if len(audio_1d) >= d2 else np.pad(audio_1d, (d2 - len(audio_1d), 0))
                return np.broadcast_to(seg.astype(np.float32), (1, ch, d2)).copy()
            if isinstance(d1, int) and isinstance(d2, int) and 8 <= d1 <= 512 and 8 <= d2 <= 2048:
                win = np.hanning(min(512, len(audio_1d))).astype(np.float32)
                seg = audio_1d[-len(win):] * win
                spec = np.abs(np.fft.rfft(seg, n=max(d2 * 2, 512)))[:d2].astype(np.float32)
                return np.broadcast_to(spec, (1, d1, d2)).copy()
            return None

        if rank == 4:
            c_dim = shape[1] if (isinstance(shape[1], int) and 1 <= shape[1] <= 4) else 1
            h_dim = shape[2] if (isinstance(shape[2], int) and 8 <= shape[2] <= 512) else 64
            w_dim = shape[3] if (isinstance(shape[3], int) and 8 <= shape[3] <= 512) else 64
            win = np.hanning(min(1024, len(audio_1d))).astype(np.float32)
            seg = audio_1d[-len(win):] * win
            mag = np.abs(np.fft.rfft(seg, n=max(w_dim * 2, 512)))[:w_dim].astype(np.float32)
            return np.broadcast_to(mag, (1, c_dim, h_dim, w_dim)).copy()

        return None

    def tick(self, enabled: bool):
        if not enabled:
            self.ensure_loaded(False)
            return
        now = time.time()
        if (now - self._last_infer) < 0.08:
            return
        self._last_infer = now

        if not self.ensure_loaded(True):
            return

        with self._lock:
            sess = self._session
            inp_name = self._input_name
            inp_shape = self._input_shape
            audio_snap = self._buf.copy()

        if sess is None or not inp_name:
            return

        rms = float(np.sqrt(np.mean(audio_snap * audio_snap)))
        if rms < 2e-5:
            with self._lock:
                self._vocal_score = 0.0
                self._beat_boost = 0.0
            return

        tensor = self._prepare_tensor(audio_snap, inp_shape or [])
        if tensor is None:
            with self._lock:
                self._vocal_score = None
                self._beat_boost = None
                self._status = f"AI Fallback: unsupported shape {inp_shape}"
            return

        try:
            outputs = sess.run(None, {inp_name: tensor})
            if not outputs:
                return
            arr0 = np.asarray(outputs[0], dtype=np.float32).flatten()
            if arr0.size == 0 or not np.all(np.isfinite(arr0)):
                return

            v_raw = float(np.mean(np.abs(arr0)))
            v_norm = float(np.clip(1.0 / (1.0 + math.exp(-4.0 * (v_raw - 0.35))), 0.0, 1.0)) if arr0.size == 1 else float(np.clip(np.tanh(v_raw * 2.2), 0.0, 1.0))

            b_norm = v_norm
            if len(outputs) > 1:
                arr1 = np.asarray(outputs[1], dtype=np.float32).flatten()
                if arr1.size > 0 and np.all(np.isfinite(arr1)):
                    b_raw = float(np.mean(np.abs(arr1)))
                    b_norm = float(np.clip(np.tanh(b_raw * 2.2), 0.0, 1.0))

            with self._lock:
                self._vocal_score = v_norm
                self._beat_boost = b_norm
        except Exception as e:
            with self._lock:
                self._vocal_score = None
                self._beat_boost = None
                self._status = f"AI Fallback: runtime error ({str(e)[:40]})"


class UltraLowLatencyDSP:
    def __init__(self, samplerate: int = 48000):
        self.sr = samplerate
        self.hop_size = 512
        self.fast_win_size = 512
        self.hires_win_size = 2048
        self.nfft = 2048
        self.freqs = np.fft.rfftfreq(self.nfft, 1.0 / self.sr).astype(np.float32)
        self.edges = np.geomspace(30, 16000, 49).astype(np.float32)

        self.band_slices = []
        for i in range(48):
            idx = np.where((self.freqs >= self.edges[i]) & (self.freqs < self.edges[i + 1]))[0]
            if len(idx) > 0:
                self.band_slices.append((int(idx[0]), int(idx[-1]) + 1))
            else:
                nearest = int(np.argmin(np.abs(self.freqs - 0.5 * (self.edges[i] + self.edges[i + 1]))))
                self.band_slices.append((nearest, nearest + 1))

        def _slice_for(lo, hi):
            idx = np.where((self.freqs >= lo) & (self.freqs <= hi))[0]
            if len(idx) == 0:
                nearest = int(np.argmin(np.abs(self.freqs - 0.5 * (lo + hi))))
                return (nearest, nearest + 1)
            return (int(idx[0]), int(idx[-1]) + 1)

        self.bass_sl = _slice_for(30.0, 115.0)
        self.lowmid_sl = _slice_for(140.0, 600.0)
        self.full_sl = _slice_for(30.0, 12000.0)

        self.beat1_sl = _slice_for(45.0, 160.0)
        self.beat2_sl = _slice_for(220.0, 1500.0)
        self.beat3_sl = _slice_for(2200.0, 10000.0)

        self.vocal_sl = _slice_for(210.0, 3400.0)
        self.air_sl = _slice_for(4800.0, 11500.0)

        self.lag_min = max(1, int(self.sr / 600.0))
        self.lag_max = min(self.nfft // 2 - 1, int(self.sr / 80.0))

        self.custom_lo = 120.0
        self.custom_hi = 450.0
        self.custom_mode = CUSTOM_TRIGGER_MODES[0]
        self.custom_sl = _slice_for(self.custom_lo, self.custom_hi)

        self.ring_l = np.zeros(self.hires_win_size, dtype=np.float32)
        self.ring_r = np.zeros(self.hires_win_size, dtype=np.float32)
        self.fast_pad = np.zeros(self.nfft, dtype=np.float32)
        self.vocal_pow_full = np.zeros(self.nfft // 2 + 1, dtype=np.float32)

        self.fast_win = np.hanning(self.fast_win_size).astype(np.float32)
        self.fast_scale = np.float32(2.0 / np.sum(self.fast_win))

        self.hires_win = np.hanning(self.hires_win_size).astype(np.float32)
        self.hires_scale = np.float32(2.0 / np.sum(self.hires_win))

        self.prev_fast_mag = None
        self.bass_peak = 0.08
        self.custom_peak = 0.04

        self.b1_hist = np.zeros(14, dtype=np.float32)
        self.b2_hist = np.zeros(14, dtype=np.float32)
        self.b3_hist = np.zeros(14, dtype=np.float32)
        self.cust_hist = np.zeros(14, dtype=np.float32)
        self.hist_idx = 0

        self.hpss_frames = 7
        v_bins = self.vocal_sl[1] - self.vocal_sl[0]
        self.vocal_spec_buf = np.zeros((self.hpss_frames, v_bins), dtype=np.float32)
        self.vocal_spec_idx = 0

        self.vocal_fast_peak = 0.012
        self.vocal_slow_peak = 0.018
        self.vocal_sustain_buf = np.zeros(6, dtype=np.float32)
        self.vocal_buf_idx = 0
        self.drum_veto_env = 0.0

        self.bass_smooth = 0.0
        self.beat1_env = 0.0
        self.beat2_env = 0.0
        self.beat3_env = 0.0
        self.voice_smooth = 0.0
        self.custom_env = 0.0
        self.vis_bands = np.zeros(48, dtype=np.float32)

    def set_custom_band(self, lo_hz: float, hi_hz: float, mode: str):
        lo = float(np.clip(lo_hz, 30.0, 15500.0))
        hi = float(np.clip(hi_hz, lo + 20.0, 16000.0))
        if abs(lo - self.custom_lo) > 0.5 or abs(hi - self.custom_hi) > 0.5:
            self.custom_lo = lo
            self.custom_hi = hi
            idx = np.where((self.freqs >= lo) & (self.freqs <= hi))[0]
            if len(idx) == 0:
                nearest = int(np.argmin(np.abs(self.freqs - 0.5 * (lo + hi))))
                self.custom_sl = (nearest, nearest + 1)
            else:
                self.custom_sl = (int(idx[0]), int(idx[-1]) + 1)
            self.custom_peak = 0.025
            self.cust_hist.fill(0.0)
        self.custom_mode = mode

    def reset(self):
        self.ring_l.fill(0.0)
        self.ring_r.fill(0.0)
        self.prev_fast_mag = None
        self.bass_peak = 0.08
        self.custom_peak = 0.04
        self.b1_hist.fill(0.0)
        self.b2_hist.fill(0.0)
        self.b3_hist.fill(0.0)
        self.cust_hist.fill(0.0)
        self.vocal_spec_buf.fill(0.0)
        self.vocal_spec_idx = 0
        self.vocal_fast_peak = 0.012
        self.vocal_slow_peak = 0.018
        self.vocal_sustain_buf.fill(0.0)
        self.vocal_buf_idx = 0
        self.drum_veto_env = 0.0
        self.bass_smooth = 0.0
        self.beat1_env = 0.0
        self.beat2_env = 0.0
        self.beat3_env = 0.0
        self.voice_smooth = 0.0
        self.custom_env = 0.0
        self.vis_bands.fill(0.0)

    def _onset_flux(self, pos_diff: np.ndarray, sl: tuple[int, int], hist: np.ndarray, mult: float, floor: float, peak_flux: float = 0.0) -> float:
        flux = float(np.mean(pos_diff[sl[0]:sl[1]]))
        hist[self.hist_idx] = flux
        if peak_flux > 0.0 and flux < peak_flux * 0.04:
            return 0.0
        base = float(np.median(hist)) + 1e-6
        excess = max(0.0, flux - base * mult)
        return float(np.clip(excess / max(base * 2.0, floor), 0.0, 1.0))

    def process(self, data: np.ndarray, compute_spectrum: bool = True):
        if data.ndim == 1:
            l_in = r_in = data.astype(np.float32, copy=False)
        else:
            l_in = data[:, 0].astype(np.float32, copy=False)
            r_in = data[:, 1].astype(np.float32, copy=False) if data.shape[1] > 1 else l_in

        hop = min(len(l_in), self.hires_win_size)
        if hop < self.hires_win_size:
            self.ring_l[:-hop] = self.ring_l[hop:]
            self.ring_r[:-hop] = self.ring_r[hop:]
            self.ring_l[-hop:] = l_in[-hop:]
            self.ring_r[-hop:] = r_in[-hop:]
        else:
            self.ring_l[:] = l_in[-self.hires_win_size:]
            self.ring_r[:] = r_in[-self.hires_win_size:]

        mid_hires = 0.5 * (self.ring_l + self.ring_r)
        mid_fast = mid_hires[-self.fast_win_size:]

        rms = float(np.sqrt(np.mean(mid_fast * mid_fast) + 1e-14))
        if rms < 2.0e-5:
            self.bass_smooth *= 0.72
            self.beat1_env *= 0.52
            self.beat2_env *= 0.52
            self.beat3_env *= 0.50
            self.voice_smooth *= 0.68
            self.custom_env *= 0.58
            self.drum_veto_env *= 0.60
            self.vis_bands.fill(0.0)
            return (
                self.vis_bands,
                0.0,
                float(self.bass_smooth),
                float(self.beat1_env),
                float(self.beat2_env),
                float(self.beat3_env),
                float(self.voice_smooth),
                float(self.custom_env),
                mid_fast,
            )

        self.fast_pad[:self.fast_win_size] = mid_fast * self.fast_win
        self.fast_pad[self.fast_win_size:] = 0.0
        mag_fast = np.abs(np.fft.rfft(self.fast_pad)) * self.fast_scale
        mag_hires = np.abs(np.fft.rfft(mid_hires * self.hires_win)) * self.hires_scale

        if compute_spectrum:
            for i, (s, e) in enumerate(self.band_slices):
                seg = mag_hires[s:e]
                val = float(np.sqrt(np.mean(seg * seg)))
                self.vis_bands[i] = min(1.0, math.log1p(val * 180.0) / 3.4)

        b_seg = mag_hires[self.bass_sl[0]:self.bass_sl[1]]
        lm_seg = mag_hires[self.lowmid_sl[0]:self.lowmid_sl[1]]
        f_seg = mag_hires[self.full_sl[0]:self.full_sl[1]]

        raw_bass = float(np.sqrt(np.mean(b_seg * b_seg)))
        raw_lowmid = float(np.sqrt(np.mean(lm_seg * lm_seg)))
        raw_full = float(np.sqrt(np.mean(f_seg * f_seg))) + 1e-8

        bass_share = raw_bass / (raw_full * 1.4 + raw_lowmid * 0.55 + 1e-8)
        bass_dom_weight = float(np.clip((bass_share - 0.35) / 0.65, 0.0, 1.0))

        self.bass_peak = max(raw_bass, self.bass_peak * 0.997, 0.025)
        norm_bass = float(np.clip((raw_bass / self.bass_peak) ** 1.30, 0.0, 1.0)) * bass_dom_weight
        if raw_bass < 0.006:
            norm_bass = 0.0
        self.bass_smooth += (norm_bass - self.bass_smooth) * 0.52

        if self.prev_fast_mag is None:
            self.prev_fast_mag = mag_fast.copy()

        pos_diff = np.maximum(0.0, mag_fast - self.prev_fast_mag)
        self.prev_fast_mag = mag_fast
        peak_bin_flux = float(np.max(pos_diff))

        b1_strength = self._onset_flux(pos_diff, self.beat1_sl, self.b1_hist, 1.45, 0.0017, peak_bin_flux)
        self.beat1_env = b1_strength if b1_strength > self.beat1_env else self.beat1_env * 0.52

        b2_strength = self._onset_flux(pos_diff, self.beat2_sl, self.b2_hist, 1.48, 0.0013, peak_bin_flux)
        self.beat2_env = b2_strength if b2_strength > self.beat2_env else self.beat2_env * 0.52

        b3_strength = self._onset_flux(pos_diff, self.beat3_sl, self.b3_hist, 1.45, 0.0010, peak_bin_flux)
        self.beat3_env = b3_strength if b3_strength > self.beat3_env else self.beat3_env * 0.48

        if self.custom_mode.startswith("Transient"):
            c_strength = self._onset_flux(pos_diff, self.custom_sl, self.cust_hist, 1.45, 0.0011, peak_bin_flux)
            self.custom_env = c_strength if c_strength > self.custom_env else self.custom_env * 0.52
        else:
            c_seg = mag_hires[self.custom_sl[0]:self.custom_sl[1]]
            raw_cust = float(np.sqrt(np.mean(c_seg * c_seg)))
            self.custom_peak = max(raw_cust, self.custom_peak * 0.994, 0.008)
            norm_cust = float(np.clip((raw_cust / self.custom_peak) ** 1.15, 0.0, 1.0))
            if raw_cust < 0.002:
                norm_cust = 0.0
            self.custom_env += (norm_cust - self.custom_env) * 0.52

        self.hist_idx = (self.hist_idx + 1) % len(self.b1_hist)

        vs, ve = self.vocal_sl
        v_mid = mag_hires[vs:ve]

        self.vocal_spec_buf[self.vocal_spec_idx] = v_mid
        self.vocal_spec_idx = (self.vocal_spec_idx + 1) % self.hpss_frames

        h_est = np.median(self.vocal_spec_buf, axis=0)
        pad_v = np.pad(v_mid, 4, mode="edge")
        p_est = np.median(np.lib.stride_tricks.sliding_window_view(pad_v, 9), axis=1)

        h2 = h_est * h_est
        p2 = (p_est * 1.65) ** 2
        h_mask = h2 / (h2 + p2 + 1e-12)
        v_harm = v_mid * h_mask

        harm_v_rms = float(np.sqrt(np.mean(v_harm * v_harm)))
        raw_v_rms = float(np.sqrt(np.mean(v_mid * v_mid))) + 1e-8
        harm_ratio = float(np.clip(harm_v_rms / raw_v_rms, 0.0, 1.0))

        self.vocal_pow_full.fill(0.0)
        self.vocal_pow_full[vs:ve] = v_harm * v_harm
        ac = np.fft.irfft(self.vocal_pow_full, n=self.nfft)
        ac0 = float(ac[0]) + 1e-12
        pitch_peak = float(np.max(ac[self.lag_min:self.lag_max])) / ac0
        voicing_score = float(np.clip((pitch_peak - 0.25) / 0.34, 0.0, 1.0))

        v_pow = (v_harm * v_harm) + 1e-12
        flatness = float(np.exp(np.mean(np.log(v_pow))) / (np.mean(v_pow) + 1e-12))
        tonal_weight = float(np.clip((0.46 - flatness) / 0.26, 0.0, 1.0))

        air_seg = mag_hires[self.air_sl[0]:self.air_sl[1]]
        air_rms = float(np.sqrt(np.mean(air_seg * air_seg)))
        hf_ratio = air_rms / (harm_v_rms + 1e-6)
        hf_clean = float(np.clip(1.25 - hf_ratio * 1.25, 0.15, 1.0))

        perc_leak = max(0.0, 1.0 - harm_ratio * 1.30)
        beat_hit = max(b1_strength * 0.90, b2_strength * 1.15, b3_strength * 1.25) * (0.30 + 0.70 * perc_leak)
        self.drum_veto_env = max(beat_hit, self.drum_veto_env * 0.72)
        impulse_veto = float(np.clip(1.0 - self.drum_veto_env * 1.15, 0.0, 1.0))

        frame_vocal = harm_v_rms * voicing_score * tonal_weight * hf_clean * impulse_veto

        self.vocal_sustain_buf[self.vocal_buf_idx] = frame_vocal
        self.vocal_buf_idx = (self.vocal_buf_idx + 1) % len(self.vocal_sustain_buf)
        sustained_vocal = float(np.median(self.vocal_sustain_buf))

        self.vocal_fast_peak = max(sustained_vocal, self.vocal_fast_peak * 0.985, 0.0010)
        self.vocal_slow_peak = max(sustained_vocal, self.vocal_slow_peak * 0.996, 0.0014)
        ref_peak = 0.65 * self.vocal_fast_peak + 0.35 * self.vocal_slow_peak

        norm_vocal = float(np.clip(((sustained_vocal / ref_peak) * 1.25) ** 0.82, 0.0, 1.0))
        if harm_v_rms < 0.0007 or voicing_score < 0.12 or tonal_weight < 0.12:
            norm_vocal = 0.0

        alpha_v = 0.54 if norm_vocal >= self.voice_smooth else 0.36
        self.voice_smooth += (norm_vocal - self.voice_smooth) * alpha_v

        return (
            self.vis_bands,
            min(1.0, rms * 6.0),
            float(self.bass_smooth),
            float(self.beat1_env),
            float(self.beat2_env),
            float(self.beat3_env),
            float(self.voice_smooth),
            float(self.custom_env),
            mid_fast,
        )


class TUFMusicRGB:
    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_NAME}  v{APP_VERSION}")
        self.root.geometry("1060x785")
        self.root.minsize(940, 700)
        self.root.configure(bg=BG_APP)

        _ensure_app_icons(ICON_ICO_PATH, ICON_PNG_PATH)
        self._apply_window_logo()

        self.kb = TUFKeyboardController()
        self.kb_live_sync = tk.BooleanVar(value=True)
        self.swap_rg = tk.BooleanVar(value=False)
        self.low_cpu_bg = tk.BooleanVar(value=True)
        self.packet_fmt = tk.StringVar(value=PACKET_FORMATS[0])
        self.kb_style = tk.StringVar(value=KB_STYLE_MODES[0])
        self._last_kb_send = 0.0
        self._last_sent_rgb = (-1, -1, -1)
        self._test_hold_until = 0.0
        self._ui_sleeping = False
        self._last_ui_draw = 0.0
        self._last_tick_perf = time.perf_counter()
        self._hw_drawer_open = False
        self._adv_audio_open = False
        self._loading_mode_vars = False

        self.mode_settings = copy.deepcopy(DEFAULT_MODE_SETTINGS)

        self._kb_lock = threading.Lock()
        self._kb_pending = None
        self._kb_event = threading.Event()
        self._kb_alive = True
        self._kb_thread = threading.Thread(target=self._kb_writer_loop, daemon=True)
        self._kb_thread.start()

        # Screen Ambient (Cinema Sync) Engine State + Perceptual OKLab Spring Smoother
        self.screen_sampler = ScreenAmbientSampler()
        self.screen_sync_on = True
        self.screen_region = tk.StringVar(value=SCREEN_REGIONS[0])
        self.screen_color_mode = tk.StringVar(value=SCREEN_COLOR_MODES[0])
        self.screen_vibrancy = tk.DoubleVar(value=1.15)
        self.screen_bright_resp = tk.DoubleVar(value=85.0)
        self.screen_dark_floor = tk.DoubleVar(value=0.0)
        self.screen_led_cal = tk.BooleanVar(value=True)
        self.screen_status = tk.StringVar(value="Cinema Sync Ready")
        self._screen_status_str = "Cinema Sync Ready"
        self._screen_raw_rgb = (0, 0, 0)
        self._screen_target_rgb = (0, 0, 0)
        self._screen_hist = [(0, 0, 0), (0, 0, 0), (0, 0, 0)]
        # Spring position & velocity in perceptual OKLab (L, a, b)
        self._screen_ok_pos = [0.0, 0.0, 0.0]
        self._screen_ok_vel = [0.0, 0.0, 0.0]
        self._screen_alive = True
        self._screen_thread = threading.Thread(target=self._screen_worker, daemon=True)
        self._screen_thread.start()

        # Keypress Hold + Fade State
        self.key_flash_ms = tk.DoubleVar(value=280.0)
        self._key_is_held = False
        self._key_fade_start = 0.0
        self._key_fade_until = 0.0
        self._last_hw_verify = 0.0
        self._last_key_label = "NONE"
        self._tk_held_keys: set[str] = set()
        self.key_monitor = GlobalKeyTapMonitor(self._on_global_key_state)
        self.root.bind_all("<KeyPress>", self._on_tk_key_press, add="+")
        self.root.bind_all("<KeyRelease>", self._on_tk_key_release, add="+")

        self.dsp = UltraLowLatencyDSP(samplerate=48000)
        self.ai_enhancer = OptionalAIVocalEnhancer()
        self.ai_enabled = tk.BooleanVar(value=False)
        self.ai_status_text = tk.StringVar(value="AI Off (Pure DSP — Ultra-Low CPU)")

        self.audio_on = False
        self.audio_thread = None
        self.ai_thread = None
        self.audio_queue = queue.Queue(maxsize=3)
        self.audio_sources = {}
        self.selected_audio_source = tk.StringVar(value="Auto (Default Playback Loopback)")

        self.level = 0.0
        self.bands = np.zeros(48, dtype=np.float32)
        self.peak_caps = np.zeros(48, dtype=np.float32)
        self.bass_val = 0.0
        self.beat1_val = 0.0
        self.beat2_val = 0.0
        self.beat3_val = 0.0
        self.voice_val = 0.0
        self.custom_val = 0.0
        self.target_energy = 0.0
        self.smooth_energy = 0.0

        self.react_to = tk.StringVar(value=REACT_TARGETS[1])
        self.custom_lo_hz = tk.DoubleVar(value=120.0)
        self.custom_hi_hz = tk.DoubleVar(value=450.0)
        self.custom_trig_mode = tk.StringVar(value=CUSTOM_TRIGGER_MODES[0])

        self.sensitivity = tk.DoubleVar(value=1.35)
        self.noise_gate = tk.DoubleVar(value=0.12)
        self.smoothing = tk.DoubleVar(value=38)
        self.speed = tk.DoubleVar(value=76)
        self.brightness = tk.DoubleVar(value=100)
        self.mode = tk.StringVar(value="Spectrum")
        self.primary = "#000000"
        self.secondary = "#ff1e38"
        self.status = tk.StringVar(value="Ready — click Start Music Sync to capture system audio")
        self.keyboard_status = tk.StringVar(value="Detecting ASUS RGB Hardware...")
        threading.Thread(target=self._probe_kb_hardware, daemon=True).start()
        self.presets = {}

        self.tray = Win32SystemTray(
            ico_path=ICON_ICO_PATH,
            on_restore=lambda: self.root.after(0, self._restore_from_tray),
            on_toggle_audio=lambda: self.root.after(0, self.toggle_audio),
            on_exit=lambda: self.root.after(0, self.close),
        )

        self._load_config()
        self._apply_mode_settings_to_vars(self.mode.get())
        self._sync_custom_dsp()
        self._build_ui()
        self._on_ai_toggle(save=False)
        self._render_mode_workspace()
        self._refresh_audio_sources()
        self._poll_audio()
        self._tick_engine()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # -------------------------------------------------------------------------
    # Screen Ambient Worker (~36 Hz Capture + 3-Frame Temporal Median Filter)
    # -------------------------------------------------------------------------
    def _screen_worker(self):
        while self._screen_alive:
            try:
                if self.mode.get() != "Screen Sync" or not self.screen_sync_on:
                    time.sleep(0.12)
                    continue
                ok, raw_rgb, cal_rgb, msg = self.screen_sampler.capture_dominant_rgb(
                    region=self.screen_region.get(),
                    color_mode=self.screen_color_mode.get(),
                    vibrancy=float(self.screen_vibrancy.get()),
                    dark_floor=float(self.screen_dark_floor.get()) / 100.0,
                    brightness_response=float(self.screen_bright_resp.get()) / 100.0,
                    led_calibrate=bool(self.screen_led_cal.get()),
                )
                if ok:
                    self._screen_raw_rgb = raw_rgb
                    # 3-frame temporal median filter eliminates single-frame flash spikes
                    # while keeping immediate response to blackouts and real scene changes
                    if cal_rgb == (0, 0, 0):
                        self._screen_hist = [(0, 0, 0), (0, 0, 0), (0, 0, 0)]
                        filt_rgb = (0, 0, 0)
                    else:
                        self._screen_hist.pop(0)
                        self._screen_hist.append(cal_rgb)
                        filt_rgb = (
                            int(sorted(c[0] for c in self._screen_hist)[1]),
                            int(sorted(c[1] for c in self._screen_hist)[1]),
                            int(sorted(c[2] for c in self._screen_hist)[1]),
                        )
                    self._screen_target_rgb = filt_rgb
                    bri_pct = int(round((max(filt_rgb) / 255.0) * 100.0))
                    if filt_rgb == (0, 0, 0):
                        self._screen_status_str = f"{msg}  •  Screen Black (LEDs OFF)"
                    else:
                        self._screen_status_str = (
                            f"{msg}  •  Screen #{raw_rgb[0]:02X}{raw_rgb[1]:02X}{raw_rgb[2]:02X}"
                            f"  →  LED #{filt_rgb[0]:02X}{filt_rgb[1]:02X}{filt_rgb[2]:02X} ({bri_pct}% Level)"
                        )
                else:
                    self._screen_status_str = msg
            except Exception as e:
                self._screen_status_str = f"Screen worker: {str(e)[:40]}"
            time.sleep(0.028)  # ~36 Hz capture

    def _toggle_screen_sync(self):
        self.screen_sync_on = not self.screen_sync_on
        if not self.screen_sync_on:
            self._screen_target_rgb = (0, 0, 0)
            self._screen_status_str = "Cinema Sync Paused (LEDs OFF)"
            self.screen_status.set(self._screen_status_str)
        self._render_mode_workspace()

    def _apply_window_logo(self):
        try:
            if os.path.isfile(ICON_ICO_PATH):
                self.root.iconbitmap(default=ICON_ICO_PATH)
        except Exception:
            pass
        try:
            if os.path.isfile(ICON_PNG_PATH):
                self._app_icon_photo = tk.PhotoImage(file=ICON_PNG_PATH)
                self.root.iconphoto(True, self._app_icon_photo)
        except Exception:
            self._app_icon_photo = None

    def _hide_to_tray(self):
        self._ui_sleeping = True
        self.root.withdraw()

    def _restore_from_tray(self):
        self._ui_sleeping = False
        self.root.deiconify()
        try:
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _is_window_minimized(self) -> bool:
        try:
            st = self.root.state()
            return st in ("iconic", "withdrawn")
        except Exception:
            return False

    def _commit_current_mode_settings(self):
        if self._loading_mode_vars:
            return
        m = self.mode.get()
        if m not in self.mode_settings:
            self.mode_settings[m] = copy.deepcopy(DEFAULT_MODE_SETTINGS.get(m, {}))
        entry = self.mode_settings[m]
        entry["brightness"] = float(self.brightness.get())

        if m == "Screen Sync":
            entry["screen_region"] = self.screen_region.get()
            entry["screen_color_mode"] = self.screen_color_mode.get()
            entry["screen_vibrancy"] = float(self.screen_vibrancy.get())
            entry["screen_bright_resp"] = float(self.screen_bright_resp.get())
            entry["smoothing"] = float(self.smoothing.get())
            entry["screen_dark_floor"] = float(self.screen_dark_floor.get())
            entry["screen_led_cal"] = bool(self.screen_led_cal.get())
            return

        entry["primary"] = self.primary
        entry["secondary"] = self.secondary
        if m in ("Breathing", "Smooth Gradient", "Spectrum", "Keypress + Music Hybrid"):
            entry["speed"] = float(self.speed.get())
        if m in ("Reactive Keypress", "Keypress + Music Hybrid"):
            entry["key_flash_ms"] = float(self.key_flash_ms.get())
        if m in ("Spectrum", "Keypress + Music Hybrid"):
            entry["react_to"] = self.react_to.get()
            entry["kb_style"] = self.kb_style.get()
            entry["sensitivity"] = float(self.sensitivity.get())
            entry["noise_gate"] = float(self.noise_gate.get())
            entry["smoothing"] = float(self.smoothing.get())
            entry["custom_lo_hz"] = float(self.custom_lo_hz.get())
            entry["custom_hi_hz"] = float(self.custom_hi_hz.get())
            entry["custom_trig_mode"] = self.custom_trig_mode.get()
            entry["ai_enabled"] = bool(self.ai_enabled.get())

    def _apply_mode_settings_to_vars(self, mode_name: str):
        self._loading_mode_vars = True
        try:
            defaults = DEFAULT_MODE_SETTINGS.get(mode_name, DEFAULT_MODE_SETTINGS["Spectrum"])
            cfg = self.mode_settings.get(mode_name, {})
            merged = {**defaults, **cfg}

            self.brightness.set(float(np.clip(merged.get("brightness", 100), 10, 100)))

            if mode_name == "Screen Sync":
                if merged.get("screen_region") in SCREEN_REGIONS:
                    self.screen_region.set(merged["screen_region"])
                cm = merged.get("screen_color_mode", "")
                if cm in SCREEN_COLOR_MODES:
                    self.screen_color_mode.set(cm)
                elif cm.startswith("Dominant"):
                    self.screen_color_mode.set(SCREEN_COLOR_MODES[0])
                self.screen_vibrancy.set(float(np.clip(merged.get("screen_vibrancy", 1.15), 0.7, 2.0)))
                self.screen_bright_resp.set(float(np.clip(merged.get("screen_bright_resp", 85), 0, 100)))
                self.smoothing.set(float(np.clip(merged.get("smoothing", 68), 5, 95)))
                self.screen_dark_floor.set(float(np.clip(merged.get("screen_dark_floor", 0), 0, 35)))
                self.screen_led_cal.set(bool(merged.get("screen_led_cal", True)))
                return

            self.primary = merged.get("primary", "#000000")
            self.secondary = merged.get("secondary", "#ff1e38")

            if "speed" in merged:
                self.speed.set(float(np.clip(merged.get("speed", 76), 5, 100)))
            if "key_flash_ms" in merged:
                self.key_flash_ms.set(float(np.clip(merged.get("key_flash_ms", 280.0), 50.0, 2000.0)))
            if "react_to" in merged:
                self.react_to.set(self._map_legacy_react(merged["react_to"]))
            if "kb_style" in merged and merged["kb_style"] in KB_STYLE_MODES:
                self.kb_style.set(merged["kb_style"])
            if "sensitivity" in merged:
                self.sensitivity.set(float(np.clip(merged["sensitivity"], 0.5, 3.5)))
            if "noise_gate" in merged:
                self.noise_gate.set(float(np.clip(merged["noise_gate"], 0.02, 0.65)))
            if "smoothing" in merged:
                self.smoothing.set(float(np.clip(merged["smoothing"], 5, 95)))
            if "custom_lo_hz" in merged:
                self.custom_lo_hz.set(float(np.clip(merged["custom_lo_hz"], 30.0, 12000.0)))
            if "custom_hi_hz" in merged:
                self.custom_hi_hz.set(float(np.clip(merged["custom_hi_hz"], 50.0, 16000.0)))
            if "custom_trig_mode" in merged and merged["custom_trig_mode"] in CUSTOM_TRIGGER_MODES:
                self.custom_trig_mode.set(merged["custom_trig_mode"])
            if "ai_enabled" in merged:
                self.ai_enabled.set(bool(merged["ai_enabled"]))
                self._on_ai_toggle(save=False)

            self._sync_custom_dsp()
        finally:
            self._loading_mode_vars = False

    def _on_setting_changed(self):
        self._commit_current_mode_settings()
        self._save_config()

    def _on_global_key_state(self, any_held: bool, new_label: str | None, is_new_press: bool):
        now = time.perf_counter()
        if new_label:
            self._last_key_label = new_label
        if any_held:
            self._key_is_held = True
            self._key_fade_until = 0.0
        else:
            if self._key_is_held:
                self._key_is_held = False
                dur_sec = max(0.05, self.key_flash_ms.get() / 1000.0)
                self._key_fade_start = now
                self._key_fade_until = now + dur_sec

    def _on_tk_key_press(self, event):
        if self.key_monitor.global_active:
            return
        sym = (event.keysym or "KEY").upper()
        is_new = sym not in self._tk_held_keys
        self._tk_held_keys.add(sym)
        self._on_global_key_state(True, sym if is_new else None, is_new)

    def _on_tk_key_release(self, event):
        if self.key_monitor.global_active:
            return
        sym = (event.keysym or "KEY").upper()
        self._tk_held_keys.discard(sym)
        self._on_global_key_state(len(self._tk_held_keys) > 0, None, False)

    def _trigger_test_tap(self):
        now = time.perf_counter()
        self._last_key_label = "TEST_TAP"
        self._key_is_held = False
        dur_sec = max(0.05, self.key_flash_ms.get() / 1000.0)
        self._key_fade_start = now
        self._key_fade_until = now + dur_sec

    def _get_key_flash_energy(self, now_perf: float) -> float:
        if self._key_is_held:
            if (now_perf - self._last_hw_verify) >= 0.08:
                self._last_hw_verify = now_perf
                if not self.key_monitor.sync_hardware_held_state() and not self._tk_held_keys:
                    self._key_is_held = False
                    dur_sec = max(0.05, self.key_flash_ms.get() / 1000.0)
                    self._key_fade_start = now_perf
                    self._key_fade_until = now_perf + dur_sec
            if self._key_is_held:
                return 1.0

        if now_perf >= self._key_fade_until:
            return 0.0
        total = max(0.05, self._key_fade_until - self._key_fade_start)
        rem = self._key_fade_until - now_perf
        frac = max(0.0, min(1.0, rem / total))
        return frac ** 1.35

    @staticmethod
    def _format_fade_ms(ms_val: float) -> str:
        ms = int(round(ms_val))
        if ms >= 1000:
            return f"{ms / 1000.0:.2f} s ({ms} ms)"
        return f"{ms} ms"

    def _kb_writer_loop(self):
        while self._kb_alive:
            self._kb_event.wait(0.25)
            self._kb_event.clear()
            with self._kb_lock:
                job = self._kb_pending
                self._kb_pending = None
            if job is not None:
                hex_c, mode_name, fmt, swap_rg = job
                self.kb.set_color(hex_c, mode_name, fmt, swap_rg=swap_rg)

    def _enqueue_kb(self, hex_color: str, mode_name: str, fmt: str):
        with self._kb_lock:
            self._kb_pending = (hex_color, mode_name, fmt, bool(self.swap_rg.get()))
        self._kb_event.set()

    def _map_legacy_react(self, val: str) -> str:
        if not val:
            return REACT_TARGETS[1]
        if val.startswith("Bass"):
            return REACT_TARGETS[0]
        if val.startswith("Beat 1") or val.startswith("Main Punch"):
            return REACT_TARGETS[1]
        if val.startswith("Beat 2"):
            return REACT_TARGETS[2]
        if val.startswith("Beat 3"):
            return REACT_TARGETS[3]
        if val.startswith("Beat"):
            return REACT_TARGETS[4]
        if val.startswith("Voice"):
            return REACT_TARGETS[5]
        if val.startswith("Custom"):
            return REACT_TARGETS[6]
        if val.startswith("All"):
            return REACT_TARGETS[7]
        return val if val in REACT_TARGETS else REACT_TARGETS[1]

    def _sync_custom_dsp(self):
        lo = float(self.custom_lo_hz.get())
        hi = float(self.custom_hi_hz.get())
        if hi <= lo + 20.0:
            hi = min(16000.0, lo + 20.0)
            self.custom_hi_hz.set(hi)
        self.dsp.set_custom_band(lo, hi, self.custom_trig_mode.get())

    def _on_ai_toggle(self, save: bool = True):
        enabled = bool(self.ai_enabled.get())
        if not enabled:
            self.ai_enhancer.ensure_loaded(False)
            self.ai_status_text.set("AI Off (Pure DSP — Ultra-Low CPU)")
        else:
            self.ai_enhancer.ensure_loaded(True)
            st, _, _ = self.ai_enhancer.get_state()
            self.ai_status_text.set(st)
        if save:
            self._on_setting_changed()

    def _load_config(self):
        path = CONFIG_PATH if os.path.isfile(CONFIG_PATH) else (
            LEGACY_CONFIG_PATH if os.path.isfile(LEGACY_CONFIG_PATH) else None
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            saved_mode = d.get("mode", "Spectrum")
            self.mode.set(saved_mode if saved_mode in VALID_MODES else "Spectrum")
            self.swap_rg.set(bool(d.get("swap_rg", False)))
            self.low_cpu_bg.set(bool(d.get("low_cpu_bg", True)))
            if d.get("packet_fmt"):
                self.packet_fmt.set(normalize_packet_format(d.get("packet_fmt")))
            self.presets = d.get("presets", {})

            saved_ms = d.get("mode_settings")
            if isinstance(saved_ms, dict):
                for m_name in VALID_MODES:
                    if m_name in saved_ms and isinstance(saved_ms[m_name], dict):
                        self.mode_settings[m_name].update(saved_ms[m_name])
            else:
                cur = self.mode.get()
                if cur in self.mode_settings:
                    for k in ("primary", "secondary", "react_to", "custom_lo_hz", "custom_hi_hz",
                              "custom_trig_mode", "kb_style", "key_flash_ms", "ai_enabled",
                              "sensitivity", "noise_gate", "smoothing", "speed", "brightness"):
                        if k in d:
                            self.mode_settings[cur][k] = d[k]
        except Exception:
            pass

    def _save_config(self):
        self._commit_current_mode_settings()
        d = {
            "mode": self.mode.get(),
            "mode_settings": self.mode_settings,
            "swap_rg": bool(self.swap_rg.get()),
            "low_cpu_bg": bool(self.low_cpu_bg.get()),
            "packet_fmt": self.packet_fmt.get(),
            "presets": self.presets,
        }
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
        except Exception:
            pass

    def _refresh_audio_sources(self):
        sources = {"Auto (Default Playback Loopback)": ("auto", None)}
        if AUDIO_AVAILABLE:
            try:
                for spk in sc.all_speakers():
                    sources[f"Loopback: {spk.name}"] = ("loopback_id", spk.id)
            except Exception:
                pass
            try:
                for mic in sc.all_microphones(include_loopback=True):
                    label = f"Device: {mic.name}"
                    if label not in sources:
                        sources[label] = ("mic_obj", mic)
            except Exception:
                pass
        self.audio_sources = sources
        if hasattr(self, "audio_src_box") and self.audio_src_box.winfo_exists():
            self.audio_src_box["values"] = list(sources.keys())
            if self.selected_audio_source.get() not in sources:
                self.selected_audio_source.set("Auto (Default Playback Loopback)")

    def _select_mode(self, mode_name: str):
        self._commit_current_mode_settings()
        self.kb_live_sync.set(True)
        if mode_name == "Screen Sync":
            self.screen_sync_on = True
        self.mode.set(mode_name)
        self._apply_mode_settings_to_vars(mode_name)
        self._render_mode_workspace()
        self._save_config()

    def _apply_profile_dict(self, p: dict):
        self._commit_current_mode_settings()
        self.kb_live_sync.set(True)
        target_mode = p.get("mode", self.mode.get())
        if target_mode not in VALID_MODES:
            target_mode = "Spectrum"
        if target_mode == "Screen Sync":
            self.screen_sync_on = True
        self.mode.set(target_mode)
        if target_mode not in self.mode_settings:
            self.mode_settings[target_mode] = copy.deepcopy(DEFAULT_MODE_SETTINGS.get(target_mode, {}))
        for k, v in p.items():
            if k != "mode":
                self.mode_settings[target_mode][k] = v
        self._apply_mode_settings_to_vars(target_mode)
        self._render_mode_workspace()
        self._save_config()

    def _build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_INPUT,
            foreground=TEXT_PRIMARY,
            bordercolor=BORDER_SUBTLE,
            arrowcolor=ACCENT_RED,
            padding=5,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            selectbackground=[("readonly", BG_INPUT)],
            selectforeground=[("readonly", TEXT_PRIMARY)],
        )
        style.configure(
            "Horizontal.TScale",
            background=BG_CARD,
            troughcolor=BG_INPUT,
            bordercolor=BG_CARD,
            lightcolor=ACCENT_RED,
            darkcolor=ACCENT_RED,
        )

        # 1. TOP COMMAND BAR
        top_bar = tk.Frame(self.root, bg=BG_HEADER, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        top_bar.pack(fill="x", padx=20, pady=(10, 8))
        tk.Frame(top_bar, bg=ACCENT_RED, width=5).pack(side="left", fill="y")

        brand_box = tk.Frame(top_bar, bg=BG_HEADER, padx=12, pady=8)
        brand_box.pack(side="left")

        logo_canvas = tk.Canvas(brand_box, width=38, height=38, bg=BG_HEADER, highlightthickness=0)
        logo_canvas.pack(side="left", padx=(0, 10))
        hex_out = []
        hex_in = []
        for k in range(6):
            ang = -math.pi / 2.0 + k * (math.pi / 3.0)
            hex_out.extend([19 + 17.5 * math.cos(ang), 19 + 17.5 * math.sin(ang)])
            hex_in.extend([19 + 14.5 * math.cos(ang), 19 + 14.5 * math.sin(ang)])
        logo_canvas.create_polygon(hex_out, fill="#0f121c", outline=ACCENT_RED, width=2)
        logo_canvas.create_polygon(hex_in, fill="#0a0c14", outline=CYBER_CYAN, width=1)
        for idx, (bh, bcol) in enumerate([(6, ACCENT_RED), (11, "#ff6928"), (15, CYBER_CYAN), (10, NEON_PURPLE), (7, ACCENT_RED)]):
            bx0 = 10.5 + idx * 3.6
            logo_canvas.create_rectangle(bx0, 27 - bh, bx0 + 2.3, 27, fill=bcol, outline="")

        text_col = tk.Frame(brand_box, bg=BG_HEADER)
        text_col.pack(side="left")
        title_line = tk.Frame(text_col, bg=BG_HEADER)
        title_line.pack(anchor="w")
        tk.Label(title_line, text=APP_TITLE, bg=BG_HEADER, fg=TEXT_PRIMARY, font=("Segoe UI", 15, "bold")).pack(side="left")
        tk.Label(title_line, text=f"  v{APP_VERSION}", bg=BG_HEADER, fg=ACCENT_RED, font=("Segoe UI", 10, "bold")).pack(side="left", pady=(3, 0))
        tk.Label(text_col, text="ASUS TUF GAMING LIGHTING ENGINE  •  AUDIO + CINEMA SCREEN SYNC", bg=BG_HEADER, fg=TEXT_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")

        top_actions = tk.Frame(top_bar, bg=BG_HEADER, padx=14)
        top_actions.pack(side="right")

        tk.Label(
            top_actions, text=WATERMARK_TEXT, bg=BG_HEADER, fg="#363e57",
            font=("Segoe UI", 7, "bold")
        ).pack(side="right", padx=(10, 0))

        tk.Button(
            top_actions, text="▾ Tray", command=self._hide_to_tray,
            bg=BG_INPUT, fg=TACTICAL_GREEN, activebackground=BORDER_ACCENT, activeforeground=TACTICAL_GREEN,
            relief="flat", padx=9, pady=5, font=("Segoe UI", 8, "bold"),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, cursor="hand2"
        ).pack(side="right", padx=(6, 0))

        self.hw_toggle_btn = tk.Button(
            top_actions, text="⚙ Hardware", command=self._toggle_hw_drawer,
            bg=BG_INPUT, fg=TEXT_PRIMARY, activebackground=BORDER_ACCENT, activeforeground=TEXT_PRIMARY,
            relief="flat", padx=10, pady=5, font=("Segoe UI", 8, "bold"),
            highlightthickness=1, highlightbackground=BORDER_ACCENT, cursor="hand2"
        )
        self.hw_toggle_btn.pack(side="right", padx=(6, 0))

        self.save_prof_btn = tk.Button(
            top_actions, text="+ Save", command=self._open_save_profile_dialog,
            bg=ACCENT_RED, fg="white", activebackground=ACCENT_RED_DARK, activeforeground="white",
            relief="flat", padx=9, pady=5, font=("Segoe UI", 8, "bold"), cursor="hand2"
        )
        self.save_prof_btn.pack(side="right", padx=(6, 0))

        all_profile_names = list(BUILT_IN_PROFILES.keys()) + [
            k for k in self.presets.keys() if k not in BUILT_IN_PROFILES
        ]
        self.preset_box = ttk.Combobox(top_actions, values=all_profile_names, state="readonly", width=28)
        self.preset_box.set("TUF Crimson Pulse (Music Beats)")
        self.preset_box.pack(side="right")
        self.preset_box.bind("<<ComboboxSelected>>", self.load_preset)

        tk.Label(top_actions, text="Preset:", bg=BG_HEADER, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(side="right", padx=(0, 5))

        # Collapsible Hardware / Driver Settings Drawer
        self.hw_drawer = tk.Frame(self.root, bg=BG_PANEL_ALT, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_ACCENT)
        hw_top = tk.Frame(self.hw_drawer, bg=BG_PANEL_ALT)
        hw_top.pack(fill="x", pady=(0, 6))
        tk.Label(hw_top, text="// UNIVERSAL ASUS TUF HARDWARE & BACKGROUND SETTINGS", bg=BG_PANEL_ALT, fg=CYBER_CYAN, font=("Segoe UI", 8, "bold")).pack(side="left")
        tk.Label(hw_top, textvariable=self.keyboard_status, bg=BG_PANEL_ALT, fg=TACTICAL_GREEN, font=("Segoe UI", 8, "bold")).pack(side="right")

        hw_row1 = tk.Frame(self.hw_drawer, bg=BG_PANEL_ALT)
        hw_row1.pack(fill="x", pady=(0, 6))
        tk.Label(hw_row1, text="Driver Protocol:", bg=BG_PANEL_ALT, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 8))
        prof_box = ttk.Combobox(hw_row1, textvariable=self.packet_fmt, values=PACKET_FORMATS, state="readonly", width=42)
        prof_box.pack(side="left")
        self.packet_fmt.trace_add("write", lambda *_: self._save_config())
        tk.Button(
            hw_row1, text="↻ Detect", command=lambda: threading.Thread(target=self._probe_kb_hardware, daemon=True).start(),
            bg=BG_INPUT, fg=CYBER_CYAN, relief="flat", padx=8, pady=3,
            font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=(6, 0))
        tk.Button(
            hw_row1, text="⚡ Calibration Wizard", command=self._launch_calibration_wizard,
            bg="#0d6e3a", fg="white", activebackground=TACTICAL_GREEN, activeforeground="#08090d",
            relief="flat", padx=9, pady=3, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="left", padx=(6, 0))

        for lbl, hex_c, bg_c in (
            ("Test Red", "#ff1e38", "#6e101c"),
            ("Test Cyan", "#00e5ff", "#0e4d5c"),
            ("Test Gold", "#ffb300", "#5c4108"),
            ("Off", "#000000", BG_INPUT),
        ):
            tk.Button(
                hw_row1, text=lbl, command=lambda c=hex_c, l=lbl: self.send_kb_test(c, l),
                bg=bg_c, fg="white", relief="flat", padx=9, pady=3,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="right", padx=(4, 0))

        hw_row2 = tk.Frame(self.hw_drawer, bg=BG_PANEL_ALT)
        hw_row2.pack(fill="x")
        tk.Checkbutton(
            hw_row2, text="Stream live output to physical keyboard", variable=self.kb_live_sync,
            bg=BG_PANEL_ALT, fg=TEXT_PRIMARY, selectcolor=BG_INPUT,
            activebackground=BG_PANEL_ALT, activeforeground=TEXT_PRIMARY, font=("Segoe UI", 8, "bold")
        ).pack(side="left")
        tk.Checkbutton(
            hw_row2, text="Swap R↔G channels", variable=self.swap_rg, command=self._save_config,
            bg=BG_PANEL_ALT, fg=SOLAR_AMBER, selectcolor=BG_INPUT,
            activebackground=BG_PANEL_ALT, activeforeground=SOLAR_AMBER, font=("Segoe UI", 8, "bold")
        ).pack(side="left", padx=(16, 0))
        if not _is_process_elevated():
            tk.Button(
                hw_row2, text="🛡 Relaunch as Admin", command=lambda: _relaunch_as_admin(self.root, self.close),
                bg=BG_INPUT, fg=CYBER_CYAN, relief="flat", padx=8, pady=2, font=("Segoe UI", 7, "bold"), cursor="hand2"
            ).pack(side="right", padx=(8, 0))
        tk.Checkbutton(
            hw_row2, text="Hibernate UI when minimized / in tray (0% GUI CPU)", variable=self.low_cpu_bg, command=self._save_config,
            bg=BG_PANEL_ALT, fg=TACTICAL_GREEN, selectcolor=BG_INPUT,
            activebackground=BG_PANEL_ALT, activeforeground=TACTICAL_GREEN, font=("Segoe UI", 8, "bold")
        ).pack(side="right")

        # 2. EFFECT MODE SELECTOR BAR
        mode_bar = tk.Frame(self.root, bg=BG_APP)
        mode_bar.pack(fill="x", padx=20, pady=(0, 8))
        self.mode_buttons = {}
        for idx, (m_key, m_label, _desc) in enumerate(MODE_TABS):
            btn = tk.Button(
                mode_bar, text=m_label,
                command=lambda mk=m_key: self._select_mode(mk),
                relief="flat", pady=8, font=("Segoe UI", 8, "bold"),
                highlightthickness=1, cursor="hand2"
            )
            btn.pack(side="left", fill="x", expand=True, padx=(0, 5 if idx < len(MODE_TABS) - 1 else 0))
            self.mode_buttons[m_key] = btn

        # 3. LIVE KEYBOARD BAR + CONTEXTUAL SPECTRUM HUD
        self.hud_card = tk.Frame(self.root, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_ACCENT)
        self.hud_card.pack(fill="x", padx=20, pady=(0, 10))

        self.preview = tk.Canvas(self.hud_card, height=44, bg=BG_CARD, highlightthickness=0)
        self.preview.pack(fill="x")

        self.hud_subtitle_text = self.preview.create_text(
            18, 22, anchor="w", text="// EFFECT: MUSIC SYNC",
            fill=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")
        )

        self.kb_hex_text = self.preview.create_text(
            820, 22, anchor="e", text=f"LIVE KEYBOARD BAR  {self.primary.upper()}",
            fill=TEXT_PRIMARY, font=("Segoe UI", 8, "bold")
        )
        self.kb_preview_swatch = self.preview.create_rectangle(
            830, 12, 1000, 32, fill=self.primary, outline=BORDER_ACCENT, width=1
        )
        self.kb_keycap_lines = [
            self.preview.create_line(848 + k * 17, 13, 848 + k * 17, 31, fill="#08090d", width=1)
            for k in range(9)
        ]

        self.spec_grid_lines = [
            self.preview.create_line(18, gy, 1000, gy, fill="#181d2c", width=1)
            for gy in (52, 80, 108, 136)
        ]
        self.custom_zone_rect = self.preview.create_rectangle(18, 42, 100, 138, fill="#112822", outline="")
        self.custom_lo_line = self.preview.create_line(18, 42, 18, 138, fill=TACTICAL_GREEN, dash=(3, 3), width=1)
        self.custom_hi_line = self.preview.create_line(100, 42, 100, 138, fill=TACTICAL_GREEN, dash=(3, 3), width=1)
        self.custom_zone_lbl = self.preview.create_text(
            59, 44, anchor="n", text="CUSTOM: 120-450 Hz", fill=TACTICAL_GREEN, font=("Segoe UI", 7, "bold")
        )
        self.spec_legend_l = self.preview.create_text(18, 156, anchor="sw", text="[ 30-160 Hz: BASS & KICK ]", fill=ACCENT_RED, font=("Segoe UI", 7, "bold"))
        self.spec_legend_c = self.preview.create_text(500, 156, anchor="s", text="[ 210-3.4k Hz: SNARE & VOICE ]", fill=NEON_PURPLE, font=("Segoe UI", 7, "bold"))
        self.spec_legend_r = self.preview.create_text(1000, 156, anchor="se", text="[ 2.2-10k Hz: HI-HAT / CRISP ]", fill=CYBER_CYAN, font=("Segoe UI", 7, "bold"))

        self.bars = []
        self.cap_bars = []
        for i in range(48):
            self.bars.append(
                self.preview.create_rectangle(18 + i * 20, 138, 29 + i * 20, 138, fill=self.primary, outline="")
            )
            self.cap_bars.append(
                self.preview.create_rectangle(18 + i * 20, 136, 29 + i * 20, 138, fill=CYBER_CYAN, outline="")
            )

        # 4. DYNAMIC EFFECT WORKSPACE CONTAINER
        self.workspace = tk.Frame(self.root, bg=BG_APP)
        self.workspace.pack(fill="both", expand=True, padx=20, pady=(0, 10))

        # 5. MINIMALIST FOOTER
        footer = tk.Frame(self.root, bg=BG_APP)
        footer.pack(fill="x", padx=20, pady=(0, 8))
        tk.Label(
            footer, text="TUF MUSIC RGB  •  PER-MODE INDEPENDENT MEMORY  •  CLICK '▾ TRAY' TO RUN IN BACKGROUND",
            bg=BG_APP, fg=TEXT_MUTED, font=("Segoe UI", 7, "bold")
        ).pack(side="left")
        tk.Button(
            footer, text="☕ Support Me", command=self._open_support_url,
            bg="#2b2109", fg=SOLAR_AMBER, activebackground=SOLAR_AMBER, activeforeground="#08090d",
            relief="flat", padx=11, pady=2, font=("Segoe UI", 7, "bold"),
            highlightthickness=1, highlightbackground=SOLAR_AMBER, cursor="hand2"
        ).pack(side="right")
        tk.Button(
            footer, text="SAVE SETTINGS", command=self._save_config,
            bg=BG_CARD, fg=TEXT_PRIMARY, activebackground=BG_INPUT, activeforeground=TEXT_PRIMARY,
            relief="flat", padx=12, pady=2, font=("Segoe UI", 7, "bold"),
            highlightthickness=1, highlightbackground=BORDER_ACCENT, cursor="hand2"
        ).pack(side="right", padx=(0, 8))
        tk.Label(
            footer, text=f"by {WATERMARK_TEXT}",
            bg=BG_APP, fg="#363e57", font=("Segoe UI", 7, "bold")
        ).pack(side="right", padx=(0, 12))

    def _probe_kb_hardware(self):
        try:
            detected = self.kb.detect_hardware()
            if is_windows_dynamic_lighting_enabled():
                detected += "  [⚠ Win11 Dynamic Lighting ON]"
            self.root.after(0, lambda: self.keyboard_status.set(detected))
        except Exception:
            pass

    def _launch_calibration_wizard(self):
        wiz = os.path.join(APP_DIR, "TUF_Hardware_Wizard.py")
        if not os.path.isfile(wiz):
            messagebox.showerror("Wizard Missing", "TUF_Hardware_Wizard.py was not found in the app folder.")
            return
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            pyw = exe[:-10] + "pythonw.exe"
            if os.path.isfile(pyw):
                exe = pyw
        self.close()
        try:
            subprocess.Popen([exe, wiz, "--launch-app"], cwd=APP_DIR)
        except Exception:
            pass

    def _open_support_url(self):
        try:
            webbrowser.open(SUPPORT_URL)
        except Exception as e:
            messagebox.showinfo("Support Infinite Studio", f"Support link:\n{SUPPORT_URL}\n\n({e})")

    def _toggle_hw_drawer(self):
        self._hw_drawer_open = not self._hw_drawer_open
        if self._hw_drawer_open:
            self.hw_drawer.pack(fill="x", padx=20, pady=(0, 8), before=self.hud_card)
            self.hw_toggle_btn.configure(bg=ACCENT_RED, fg="white", highlightbackground=ACCENT_RED)
        else:
            self.hw_drawer.pack_forget()
            self.hw_toggle_btn.configure(bg=BG_INPUT, fg=TEXT_PRIMARY, highlightbackground=BORDER_ACCENT)

    def _open_save_profile_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Save Custom Preset")
        win.geometry("360x135")
        win.resizable(False, False)
        win.configure(bg=BG_CARD)
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="Enter a name for this lighting preset:", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=16, pady=(14, 6))
        ent = tk.Entry(win, bg=BG_INPUT, fg=TEXT_PRIMARY, insertbackground=ACCENT_RED, relief="flat", font=("Segoe UI", 10))
        ent.pack(fill="x", padx=16, ipady=4)
        ent.focus_set()

        def _do_save(_e=None):
            name = ent.get().strip()
            if not name:
                return
            self._commit_current_mode_settings()
            cur_mode = self.mode.get()
            snap = copy.deepcopy(self.mode_settings.get(cur_mode, {}))
            snap["mode"] = cur_mode
            self.presets[name] = snap
            all_profile_names = list(BUILT_IN_PROFILES.keys()) + [
                k for k in self.presets.keys() if k not in BUILT_IN_PROFILES
            ]
            self.preset_box["values"] = all_profile_names
            self.preset_box.set(name)
            self._save_config()
            win.destroy()

        ent.bind("<Return>", _do_save)
        btn_f = tk.Frame(win, bg=BG_CARD)
        btn_f.pack(fill="x", padx=16, pady=(12, 0))
        tk.Button(btn_f, text="Save Preset", command=_do_save, bg=ACCENT_RED, fg="white", relief="flat", padx=14, pady=4, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="right")
        tk.Button(btn_f, text="Cancel", command=win.destroy, bg=BG_INPUT, fg=TEXT_SECONDARY, relief="flat", padx=12, pady=4, font=("Segoe UI", 8), cursor="hand2").pack(side="right", padx=(0, 8))

    def _render_mode_workspace(self):
        mode = self.mode.get()

        for m_key, btn in self.mode_buttons.items():
            if m_key == mode:
                btn.configure(bg=ACCENT_RED, fg="white", highlightbackground=ACCENT_RED_GLOW)
            else:
                btn.configure(bg=BG_CARD, fg=TEXT_SECONDARY, highlightbackground=BORDER_SUBTLE)

        is_audio_mode = mode in ("Spectrum", "Keypress + Music Hybrid")
        self.preview.configure(height=168 if is_audio_mode else 44)
        spec_state = "normal" if is_audio_mode else "hidden"
        for item in (*self.spec_grid_lines, self.spec_legend_l, self.spec_legend_c, self.spec_legend_r, *self.bars, *self.cap_bars):
            self.preview.itemconfigure(item, state=spec_state)

        is_custom = is_audio_mode and self.react_to.get().startswith("Custom")
        cust_state = "normal" if is_custom else "hidden"
        for item in (self.custom_zone_rect, self.custom_lo_line, self.custom_hi_line, self.custom_zone_lbl):
            self.preview.itemconfigure(item, state=cust_state)

        for w in self.workspace.winfo_children():
            w.destroy()
        self.meter_bars = {}
        self.screen_live_swatch = None
        self.screen_raw_swatch = None

        mode_desc = next((d for k, _, d in MODE_TABS if k == mode), "")

        # =====================================================================
        # SCREEN SYNC (CINEMA AMBIENT LIGHT + ADAPTIVE BRIGHTNESS) WORKSPACE
        # =====================================================================
        if mode == "Screen Sync":
            center_wrap = tk.Frame(self.workspace, bg=BG_APP)
            center_wrap.pack(fill="both", expand=True)

            card = tk.Frame(
                center_wrap, bg=BG_CARD, padx=26, pady=15,
                highlightthickness=1, highlightbackground=BORDER_ACCENT
            )
            card.place(relx=0.5, rely=0.47, anchor="center", width=650)

            hdr_row = tk.Frame(card, bg=BG_CARD)
            hdr_row.pack(fill="x")
            tk.Label(hdr_row, text="SCREEN SYNC  //  CINEMA AMBIENT + ADAPTIVE BRIGHTNESS", bg=BG_CARD, fg=CYBER_CYAN, font=("Segoe UI", 10, "bold")).pack(side="left")

            tk.Button(
                hdr_row,
                text="■ Pause Sync" if self.screen_sync_on else "▶ Resume Sync",
                command=self._toggle_screen_sync,
                bg="#262c40" if self.screen_sync_on else ACCENT_RED,
                fg="white", relief="flat", padx=10, pady=2,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="right")

            tk.Label(card, text=mode_desc, bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w", pady=(1, 8))

            # Dual Live Swatch Banner: Screen Detected -> Smoothed LED Output
            banner = tk.Frame(card, bg=BG_PANEL_ALT, padx=12, pady=7, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
            banner.pack(fill="x", pady=(0, 6))
            self.screen_raw_swatch = tk.Label(
                banner, text=" SCR ", bg="#000000", fg="#ffffff", font=("Segoe UI", 6, "bold"),
                highlightthickness=1, highlightbackground=BORDER_ACCENT
            )
            self.screen_raw_swatch.pack(side="left", padx=(0, 4))
            self.screen_live_swatch = tk.Label(
                banner, text=" LED ", bg="#000000", fg="#ffffff", font=("Segoe UI", 6, "bold"),
                highlightthickness=1, highlightbackground=CYBER_CYAN
            )
            self.screen_live_swatch.pack(side="left", padx=(0, 10))
            tk.Label(banner, textvariable=self.screen_status, bg=BG_PANEL_ALT, fg=TEXT_PRIMARY, font=("Segoe UI", 8, "bold")).pack(side="left")

            # Two-column dropdown row: Capture Region + Color Extraction Mode
            sel_row = tk.Frame(card, bg=BG_CARD)
            sel_row.pack(fill="x", pady=(2, 2))

            col_l = tk.Frame(sel_row, bg=BG_CARD)
            col_l.pack(side="left", fill="x", expand=True, padx=(0, 6))
            tk.Label(col_l, text="Screen Capture Region", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 2))
            reg_cb = ttk.Combobox(col_l, textvariable=self.screen_region, values=SCREEN_REGIONS, state="readonly")
            reg_cb.pack(fill="x")
            reg_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_setting_changed())

            col_r = tk.Frame(sel_row, bg=BG_CARD)
            col_r.pack(side="left", fill="x", expand=True, padx=(6, 0))
            tk.Label(col_r, text="Color Extraction Algorithm", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 2))
            cm_cb = ttk.Combobox(col_r, textvariable=self.screen_color_mode, values=SCREEN_COLOR_MODES, state="readonly")
            cm_cb.pack(fill="x")
            cm_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_setting_changed())

            self._slider(card, "Adaptive Screen Brightness Response (Dims on Dark Scenes, Surges on Bright)", self.screen_bright_resp, 0, 100, fmt="{:.0f}%")
            self._slider(card, "Color Vibrancy / Saturation Boost", self.screen_vibrancy, 0.7, 2.0, fmt="{:.2f}x")
            self._slider(card, "OKLab Silky Transition Smoothness (100 Hz Spring)", self.smoothing, 5, 95, fmt="{:.0f}%")
            self._slider(card, "Black Screen Glow Floor (0% = Turns LEDs OFF)", self.screen_dark_floor, 0, 35, fmt="{:.0f}%")
            self._slider(card, "Max Keyboard Brightness Cap", self.brightness, 10, 100, fmt="{:.0f}%")

            tk.Checkbutton(
                card,
                text="TUF LED Color Calibration (Balances Green/Blue LEDs for True Yellow, Orange & White)",
                variable=self.screen_led_cal,
                command=self._on_setting_changed,
                bg=BG_CARD, fg=TACTICAL_GREEN, selectcolor=BG_INPUT,
                activebackground=BG_CARD, activeforeground=TACTICAL_GREEN,
                font=("Segoe UI", 8, "bold")
            ).pack(anchor="w", pady=(7, 0))
            return

        # =====================================================================
        # OTHER NON-AUDIO MODES: Clean, Centered Single-Card Workspace
        # =====================================================================
        if not is_audio_mode:
            center_wrap = tk.Frame(self.workspace, bg=BG_APP)
            center_wrap.pack(fill="both", expand=True)

            card = tk.Frame(
                center_wrap, bg=BG_CARD, padx=26, pady=20,
                highlightthickness=1, highlightbackground=BORDER_ACCENT
            )
            card.place(relx=0.5, rely=0.46, anchor="center", width=580)

            hdr_row = tk.Frame(card, bg=BG_CARD)
            hdr_row.pack(fill="x")
            tk.Label(hdr_row, text=mode.upper(), bg=BG_CARD, fg=ACCENT_RED_GLOW, font=("Segoe UI", 12, "bold")).pack(side="left")
            tk.Label(hdr_row, text="SAVED INDEPENDENTLY", bg=BG_PANEL_ALT, fg=CYBER_CYAN, font=("Segoe UI", 7, "bold"), padx=8, pady=2).pack(side="right")

            tk.Label(card, text=mode_desc, bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w", pady=(1, 12))

            if mode == "Static":
                self._colour_row(card, "Keyboard Color", "primary")
                self._quick_swatch_strip(card, target="primary")
                self._slider(card, "Keyboard Brightness", self.brightness, 10, 100, fmt="{:.0f}%")

            elif mode == "Breathing":
                self._colour_row(card, "Base Color (Dim Phase)", "primary")
                self._colour_row(card, "Pulse Color (Bright Phase)", "secondary")
                self._quick_swatch_strip(card, target="secondary")
                self._slider(card, "Breathing Speed", self.speed, 5, 100, fmt="{:.0f}%")
                self._slider(card, "Max Brightness", self.brightness, 10, 100, fmt="{:.0f}%")

            elif mode == "Smooth Gradient":
                self._colour_row(card, "Gradient Start Color", "primary")
                self._colour_row(card, "Gradient End Color", "secondary")
                self._quick_swatch_strip(card, target="secondary")
                self._slider(card, "Color Cycle Speed", self.speed, 5, 100, fmt="{:.0f}%")
                self._slider(card, "Max Brightness", self.brightness, 10, 100, fmt="{:.0f}%")

            elif mode == "Reactive Keypress":
                self._colour_row(card, "Resting Color (Keys Released)", "primary")
                self._colour_row(card, "Active Color (While Key Held)", "secondary")
                self._quick_swatch_strip(card, target="secondary")

                kf_wrap = tk.Frame(card, bg=BG_PANEL_ALT, padx=12, pady=10, highlightthickness=1, highlightbackground=ACCENT_RED_DARK)
                kf_wrap.pack(fill="x", pady=(10, 4))
                kf_hdr = tk.Frame(kf_wrap, bg=BG_PANEL_ALT)
                kf_hdr.pack(fill="x")
                tk.Label(kf_hdr, text="Key Release Fade Time", bg=BG_PANEL_ALT, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold")).pack(side="left")
                self.flash_ms_lbl = tk.Label(kf_hdr, text=self._format_fade_ms(self.key_flash_ms.get()), bg=BG_PANEL_ALT, fg=CYBER_CYAN, font=("Segoe UI", 9, "bold"))
                self.flash_ms_lbl.pack(side="right")

                def _on_kp_fade(_v):
                    self.flash_ms_lbl.configure(text=self._format_fade_ms(self.key_flash_ms.get()))
                    self._on_setting_changed()

                ttk.Scale(kf_wrap, from_=50.0, to=2000.0, variable=self.key_flash_ms, command=_on_kp_fade).pack(fill="x", pady=(4, 4))
                kf_sub = tk.Frame(kf_wrap, bg=BG_PANEL_ALT)
                kf_sub.pack(fill="x")
                is_admin = _is_process_elevated()
                if is_admin:
                    priv_txt = f"● {self.key_monitor.backend_name}  •  ADMIN (Works in Task Manager)"
                    priv_col = TACTICAL_GREEN
                else:
                    priv_txt = "⚠ Standard User (Windows UIPI blocks Task Manager)"
                    priv_col = SOLAR_AMBER
                tk.Label(kf_sub, text=priv_txt, bg=BG_PANEL_ALT, fg=priv_col, font=("Segoe UI", 7, "bold")).pack(side="left")
                tk.Button(
                    kf_sub, text="Test Flash", command=self._trigger_test_tap,
                    bg=ACCENT_RED, fg="white", relief="flat", padx=9, pady=2, font=("Segoe UI", 7, "bold"), cursor="hand2"
                ).pack(side="right")
                if not is_admin:
                    tk.Button(
                        kf_sub, text="Fix Task Mgr (Admin)", command=lambda: _relaunch_as_admin(self.root, self.close),
                        bg=BG_INPUT, fg=CYBER_CYAN, relief="flat", padx=9, pady=2, font=("Segoe UI", 7, "bold"), cursor="hand2"
                    ).pack(side="right", padx=(0, 6))

                self._slider(card, "Max Brightness", self.brightness, 10, 100, fmt="{:.0f}%")
            return

        # =====================================================================
        # AUDIO MODES ("Spectrum" & "Keypress + Music Hybrid")
        # =====================================================================
        left = tk.Frame(self.workspace, bg=BG_CARD, padx=16, pady=14, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        left.pack(side="left", fill="both", expand=True, padx=(0, 7))

        right = tk.Frame(self.workspace, bg=BG_CARD, padx=16, pady=14, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        right.pack(side="left", fill="both", expand=True, padx=(7, 0))

        tk.Label(left, text="COLORS & SOUND TRIGGER", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self._colour_row(left, "Resting Color (Quiet)", "primary")
        self._colour_row(left, "Peak Flash Color (Beat / Voice)", "secondary")

        tk.Label(left, text="React To (Isolated Sound Detector)", bg=BG_CARD, fg=CYBER_CYAN, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(10, 2))
        react_cb = ttk.Combobox(left, textvariable=self.react_to, values=REACT_TARGETS, state="readonly")
        react_cb.pack(fill="x")
        react_cb.bind("<<ComboboxSelected>>", lambda _e: (self._on_setting_changed(), self._render_mode_workspace()))

        if self.react_to.get().startswith("Custom"):
            cust_box = tk.Frame(left, bg=BG_PANEL_ALT, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_ACCENT)
            cust_box.pack(fill="x", pady=(8, 2))
            chdr = tk.Frame(cust_box, bg=BG_PANEL_ALT)
            chdr.pack(fill="x")
            tk.Label(chdr, text="CUSTOM HZ RANGE", bg=BG_PANEL_ALT, fg=TACTICAL_GREEN, font=("Segoe UI", 7, "bold")).pack(side="left")
            tcb = ttk.Combobox(chdr, textvariable=self.custom_trig_mode, values=CUSTOM_TRIGGER_MODES, state="readonly", width=20)
            tcb.pack(side="right")
            tcb.bind("<<ComboboxSelected>>", lambda _e: (self._sync_custom_dsp(), self._on_setting_changed()))
            self._custom_hz_slider(cust_box, "Low Cut", self.custom_lo_hz, 30.0, 12000.0, is_low=True)
            self._custom_hz_slider(cust_box, "High Cut", self.custom_hi_hz, 50.0, 16000.0, is_low=False)

        tk.Label(left, text="Lighting Style", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(10, 2))
        style_cb = ttk.Combobox(left, textvariable=self.kb_style, values=KB_STYLE_MODES, state="readonly")
        style_cb.pack(fill="x")
        style_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_setting_changed())

        if mode == "Keypress + Music Hybrid":
            kf_wrap = tk.Frame(left, bg=BG_PANEL_ALT, padx=10, pady=8, highlightthickness=1, highlightbackground=ACCENT_RED_DARK)
            kf_wrap.pack(fill="x", pady=(10, 0))
            kf_hdr = tk.Frame(kf_wrap, bg=BG_PANEL_ALT)
            kf_hdr.pack(fill="x")
            tk.Label(kf_hdr, text="Key Release Fade Time", bg=BG_PANEL_ALT, fg=ACCENT_RED_GLOW, font=("Segoe UI", 8, "bold")).pack(side="left")
            self.flash_ms_lbl = tk.Label(kf_hdr, text=self._format_fade_ms(self.key_flash_ms.get()), bg=BG_PANEL_ALT, fg=CYBER_CYAN, font=("Segoe UI", 8, "bold"))
            self.flash_ms_lbl.pack(side="right")

            def _on_hyb_fade(_v):
                self.flash_ms_lbl.configure(text=self._format_fade_ms(self.key_flash_ms.get()))
                self._on_setting_changed()

            ttk.Scale(kf_wrap, from_=50.0, to=2000.0, variable=self.key_flash_ms, command=_on_hyb_fade).pack(fill="x", pady=(3, 0))

        tk.Label(right, text="MUSIC CAPTURE & BRIGHTNESS", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))

        src_row = tk.Frame(right, bg=BG_CARD)
        src_row.pack(fill="x", pady=(0, 4))
        self.audio_src_box = ttk.Combobox(src_row, textvariable=self.selected_audio_source, state="readonly")
        self.audio_src_box["values"] = list(self.audio_sources.keys())
        self.audio_src_box.pack(side="left", fill="x", expand=True)
        tk.Button(
            src_row, text="↻", command=self._refresh_audio_sources, bg=BG_INPUT, fg=CYBER_CYAN,
            relief="flat", padx=8, pady=3, cursor="hand2"
        ).pack(side="left", padx=(5, 0))

        self.audio_btn = tk.Button(
            right,
            text="■  Stop Music Sync" if self.audio_on else "▶  Start Music Sync",
            command=self.toggle_audio,
            bg="#262c40" if self.audio_on else ACCENT_RED,
            fg="white",
            activebackground=ACCENT_RED_DARK, activeforeground="white",
            relief="flat", pady=9, font=("Segoe UI", 10, "bold"), cursor="hand2"
        )
        self.audio_btn.pack(fill="x", pady=(6, 4))

        tk.Label(right, textvariable=self.status, bg=BG_CARD, fg=TEXT_SECONDARY, wraplength=440, justify="left", font=("Segoe UI", 8)).pack(anchor="w")

        meters = tk.Frame(right, bg=BG_CARD)
        meters.pack(fill="x", pady=(8, 6))
        meter_colors = {
            "BASS": SOLAR_AMBER,
            "BEAT 1": ACCENT_RED,
            "BEAT 2": "#ff6d00",
            "BEAT 3": CYBER_CYAN,
            "VOICE": NEON_PURPLE,
            "CUSTOM": TACTICAL_GREEN,
        }
        for idx, name in enumerate(("BASS", "BEAT 1", "BEAT 2", "BEAT 3", "VOICE", "CUSTOM")):
            col = tk.Frame(meters, bg=BG_CARD)
            col.pack(side="left", fill="x", expand=True, padx=(0, 4 if idx < 5 else 0))
            tk.Label(col, text=name, bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w")
            c = tk.Canvas(col, height=7, bg=BG_INPUT, highlightthickness=0)
            c.pack(fill="x", pady=(2, 0))
            rect = c.create_rectangle(0, 0, 0, 7, fill=meter_colors[name], outline="")
            self.meter_bars[name] = (c, rect)

        self._slider(right, "Music Sensitivity", self.sensitivity, 0.5, 3.5, fmt="{:.2f}x")
        self._slider(right, "Keyboard Brightness", self.brightness, 10, 100, fmt="{:.0f}%")

        adv_hdr = tk.Frame(right, bg=BG_CARD)
        adv_hdr.pack(fill="x", pady=(10, 0))

        def _toggle_adv():
            self._adv_audio_open = not self._adv_audio_open
            self._render_mode_workspace()

        tk.Button(
            adv_hdr,
            text="▾ Hide Advanced DSP & AI Tuning" if self._adv_audio_open else "▸ Advanced DSP & AI Tuning (Gate, Smoothing, AI)",
            command=_toggle_adv,
            bg=BG_PANEL_ALT, fg=TEXT_SECONDARY, activebackground=BG_INPUT, activeforeground=TEXT_PRIMARY,
            relief="flat", padx=8, pady=4, font=("Segoe UI", 7, "bold"), anchor="w", cursor="hand2"
        ).pack(fill="x")

        if self._adv_audio_open:
            adv_box = tk.Frame(right, bg=BG_PANEL_ALT, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
            adv_box.pack(fill="x", pady=(4, 0))
            self._slider(adv_box, "Noise Floor Gate", self.noise_gate, 0.02, 0.65, fmt="{:.2f}", card_bg=BG_PANEL_ALT)
            self._slider(adv_box, "Anti-Flicker Smoothing", self.smoothing, 5, 95, fmt="{:.0f}%", card_bg=BG_PANEL_ALT)
            self._slider(adv_box, "Decay Speed", self.speed, 5, 100, fmt="{:.0f}%", card_bg=BG_PANEL_ALT)

            tk.Checkbutton(
                adv_box,
                text="Enable ONNX AI Neural Vocal Enhancer (More CPU)",
                variable=self.ai_enabled,
                command=self._on_ai_toggle,
                bg=BG_PANEL_ALT, fg=TEXT_PRIMARY, selectcolor=BG_INPUT,
                activebackground=BG_PANEL_ALT, activeforeground=TEXT_PRIMARY,
                font=("Segoe UI", 8, "bold")
            ).pack(anchor="w", pady=(6, 0))
            tk.Label(adv_box, textvariable=self.ai_status_text, bg=BG_PANEL_ALT, fg=TEXT_SECONDARY, font=("Segoe UI", 7)).pack(anchor="w")

    def _quick_swatch_strip(self, parent, target: str = "secondary"):
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", pady=(8, 4))
        tk.Label(row, text="Quick Colors:", bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 7, "bold")).pack(side="left", padx=(0, 8))

        def _pick_swatch(hex_c: str):
            setattr(self, target, hex_c)
            sw = getattr(self, target + "_swatch", None)
            if sw is not None and sw.winfo_exists():
                sw.configure(bg=hex_c)
            self._on_setting_changed()

        for _name, hex_c in QUICK_COLOR_SWATCHES:
            b = tk.Button(
                row, text="  ", bg=hex_c, activebackground=hex_c,
                command=lambda c=hex_c: _pick_swatch(c),
                relief="flat", padx=7, pady=1,
                highlightthickness=1, highlightbackground=BORDER_ACCENT, cursor="hand2"
            )
            b.pack(side="left", padx=(0, 5))

    def _custom_hz_slider(self, parent, label, var, lo, hi, is_low: bool):
        hdr = tk.Frame(parent, bg=BG_PANEL_ALT)
        hdr.pack(fill="x", pady=(4, 0))
        tk.Label(hdr, text=label, bg=BG_PANEL_ALT, fg=TEXT_SECONDARY, font=("Segoe UI", 7, "bold")).pack(side="left")
        val_lbl = tk.Label(hdr, text=f"{int(var.get())} Hz", bg=BG_PANEL_ALT, fg=TACTICAL_GREEN, font=("Segoe UI", 7, "bold"))
        val_lbl.pack(side="right")

        if is_low:
            self.lo_hz_lbl = val_lbl
        else:
            self.hi_hz_lbl = val_lbl

        def on_slide(_v):
            if is_low:
                if self.custom_lo_hz.get() >= self.custom_hi_hz.get() - 20.0:
                    new_hi = min(16000.0, self.custom_lo_hz.get() + 20.0)
                    self.custom_hi_hz.set(new_hi)
                    if hasattr(self, "hi_hz_lbl") and self.hi_hz_lbl.winfo_exists():
                        self.hi_hz_lbl.configure(text=f"{int(new_hi)} Hz")
            else:
                if self.custom_hi_hz.get() <= self.custom_lo_hz.get() + 20.0:
                    new_lo = max(30.0, self.custom_hi_hz.get() - 20.0)
                    self.custom_lo_hz.set(new_lo)
                    if hasattr(self, "lo_hz_lbl") and self.lo_hz_lbl.winfo_exists():
                        self.lo_hz_lbl.configure(text=f"{int(new_lo)} Hz")
            val_lbl.configure(text=f"{int(var.get())} Hz")
            self._sync_custom_dsp()
            self._on_setting_changed()

        ttk.Scale(parent, from_=lo, to=hi, variable=var, command=on_slide).pack(fill="x")

    def send_kb_test(self, hex_color: str, label: str):
        # Hold test color briefly (2.5s) instead of permanently unchecking Stream Live Output
        self._test_hold_until = time.time() + 2.5
        self._last_sent_rgb = (-1, -1, -1)
        fmt = self.packet_fmt.get()
        swap = bool(self.swap_rg.get())
        self.preview.itemconfigure(self.kb_preview_swatch, fill=hex_color)
        self.preview.itemconfigure(self.kb_hex_text, text=f"TEST COLOR ({label.upper()})  {hex_color.upper()}")
        self.keyboard_status.set(f"Sending {label}...")

        def worker():
            ok, msg = self.kb.set_color(hex_color, "Static", fmt, swap_rg=swap)
            self.root.after(0, lambda: self.keyboard_status.set(msg if ok else f"Error: {msg}"))

        threading.Thread(target=worker, daemon=True).start()

    def _slider(self, parent, label, var, lo, hi, fmt="{:.2f}", card_bg=BG_CARD):
        wrap = tk.Frame(parent, bg=card_bg)
        wrap.pack(fill="x", pady=(5, 0))
        hdr = tk.Frame(wrap, bg=card_bg)
        hdr.pack(fill="x")
        tk.Label(hdr, text=label, bg=card_bg, fg=TEXT_SECONDARY, font=("Segoe UI", 8, "bold")).pack(side="left")
        val_lbl = tk.Label(hdr, text=fmt.format(var.get()), bg=card_bg, fg=ACCENT_RED_GLOW, font=("Segoe UI", 8, "bold"))
        val_lbl.pack(side="right")

        def on_slide(_v):
            val_lbl.configure(text=fmt.format(var.get()))
            self._on_setting_changed()

        ttk.Scale(wrap, from_=lo, to=hi, variable=var, command=on_slide).pack(fill="x", pady=(2, 0))
        return wrap

    def _colour_row(self, parent, label, which):
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text=label, bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9, "bold")).pack(side="left")
        swatch = tk.Label(
            row, text="          ", bg=getattr(self, which), relief="flat",
            highlightthickness=1, highlightbackground=BORDER_ACCENT
        )
        swatch.pack(side="right", padx=(8, 0))
        tk.Button(
            row, text="Choose Color", command=lambda: self.choose_colour(which),
            bg=BG_INPUT, fg=TEXT_PRIMARY, activebackground=BORDER_ACCENT, activeforeground=TEXT_PRIMARY,
            relief="flat", padx=12, pady=3, font=("Segoe UI", 8, "bold"), cursor="hand2"
        ).pack(side="right")
        setattr(self, which + "_swatch", swatch)

    def choose_colour(self, which):
        chosen = colorchooser.askcolor(color=getattr(self, which), title="Select " + which + " color")[1]
        if chosen:
            self.kb_live_sync.set(True)
            self._test_hold_until = 0.0
            setattr(self, which, chosen.lower())
            sw = getattr(self, which + "_swatch", None)
            if sw is not None and sw.winfo_exists():
                sw.configure(bg=chosen)
            self._on_setting_changed()

    def load_preset(self, _event=None):
        sel = self.preset_box.get()
        p = self.presets.get(sel) or BUILT_IN_PROFILES.get(sel)
        if not p:
            return
        self._apply_profile_dict(p)

    def toggle_audio(self):
        if self.audio_on:
            self.audio_on = False
            if hasattr(self, "audio_btn") and self.audio_btn.winfo_exists():
                self.audio_btn.configure(text="▶  Start Music Sync", bg=ACCENT_RED)
            self.status.set("Stopped")
            return
        if not AUDIO_AVAILABLE:
            messagebox.showerror("Missing Dependency", "Run SETUP.bat first, then reopen TUF Music RGB.")
            return
        self.kb_live_sync.set(True)
        self._test_hold_until = 0.0
        self.dsp.reset()
        self._sync_custom_dsp()
        self.audio_on = True
        if hasattr(self, "audio_btn") and self.audio_btn.winfo_exists():
            self.audio_btn.configure(text="■  Stop Music Sync", bg="#262c40")
        self.status.set("Connecting to system loopback audio...")
        self.audio_thread = threading.Thread(target=self._audio_worker, daemon=True)
        self.audio_thread.start()
        if self.ai_thread is None or not self.ai_thread.is_alive():
            self.ai_thread = threading.Thread(target=self._ai_worker, daemon=True)
            self.ai_thread.start()

    def _ai_worker(self):
        while self.audio_on:
            enabled = bool(self.ai_enabled.get())
            self.ai_enhancer.tick(enabled)
            time.sleep(0.05 if enabled else 0.35)

    def _resolve_loopback_mic(self):
        choice = self.selected_audio_source.get()
        kind, payload = self.audio_sources.get(choice, ("auto", None))
        if kind == "mic_obj" and payload is not None:
            return payload, payload.name
        if kind == "loopback_id" and payload is not None:
            mic = sc.get_microphone(id=str(payload), include_loopback=True)
            return mic, mic.name

        speaker = sc.default_speaker()
        for candidate in (str(speaker.id), str(speaker.name)):
            try:
                mic = sc.get_microphone(id=candidate, include_loopback=True)
                if mic is not None:
                    return mic, speaker.name
            except Exception:
                pass
        for mic in sc.all_microphones(include_loopback=True):
            if getattr(mic, "isloopback", False):
                return mic, mic.name
        return sc.default_microphone(), sc.default_microphone().name

    def _audio_worker(self):
        try:
            ctypes.windll.ole32.CoInitializeEx(None, 0x0)
        except Exception:
            pass
        try:
            mic, dev_name = self._resolve_loopback_mic()
            with mic.recorder(samplerate=48000, channels=2, blocksize=512) as recorder:
                self.audio_queue.put(("status", f"Active (10.6 ms hop) — {dev_name}"))
                while self.audio_on:
                    data = recorder.record(numframes=512)
                    if data is None or len(data) == 0:
                        continue
                    packet = self.dsp.process(data, compute_spectrum=not self._ui_sleeping)
                    mono_hop = packet[8]
                    self.ai_enhancer.push_samples(mono_hop, bool(self.ai_enabled.get()))
                    try:
                        if self.audio_queue.full():
                            self.audio_queue.get_nowait()
                        self.audio_queue.put_nowait(("data", packet[:8]))
                    except (queue.Empty, queue.Full):
                        pass
        except Exception as e:
            self.audio_queue.put(("error", str(e)[:180]))

    def _poll_audio(self):
        try:
            if self.ai_enabled.get():
                ai_st, ai_vocal, ai_beat = self.ai_enhancer.get_state()
                self.ai_status_text.set(ai_st)
            else:
                ai_vocal = ai_beat = None

            while True:
                kind, payload = self.audio_queue.get_nowait()
                if kind == "status":
                    self.status.set(payload)
                elif kind == "error":
                    self.audio_on = False
                    if hasattr(self, "audio_btn") and self.audio_btn.winfo_exists():
                        self.audio_btn.configure(text="▶  Start Music Sync", bg=ACCENT_RED)
                    self.status.set("Audio error: " + payload)
                elif kind == "data":
                    (
                        self.bands,
                        self.level,
                        self.bass_val,
                        self.beat1_val,
                        self.beat2_val,
                        self.beat3_val,
                        dsp_voice,
                        self.custom_val,
                    ) = payload

                    if ai_vocal is not None:
                        self.voice_val = float(np.clip(0.55 * ai_vocal + 0.45 * dsp_voice, 0.0, 1.0))
                    else:
                        self.voice_val = dsp_voice

                    b1 = self.beat1_val
                    b2 = self.beat2_val
                    b3 = self.beat3_val
                    if ai_beat is not None:
                        b1 = float(np.clip(max(b1, b1 * 0.75 + ai_beat * 0.35), 0.0, 1.0))
                        b2 = float(np.clip(max(b2, b2 * 0.75 + ai_beat * 0.35), 0.0, 1.0))

                    focus = self.react_to.get()
                    if focus.startswith("Bass"):
                        raw_focus = self.bass_val
                    elif focus.startswith("Beat 1"):
                        raw_focus = b1
                    elif focus.startswith("Beat 2"):
                        raw_focus = b2
                    elif focus.startswith("Beat 3"):
                        raw_focus = b3
                    elif focus.startswith("Beats:"):
                        raw_focus = max(b1, b2, b3)
                    elif focus.startswith("Voice"):
                        raw_focus = self.voice_val
                    elif focus.startswith("Custom"):
                        raw_focus = self.custom_val
                    else:
                        raw_focus = max(
                            self.bass_val * 0.85,
                            b1 * 0.90,
                            b2 * 0.90,
                            b3 * 0.85,
                            self.voice_val * 0.85,
                        )

                    scaled = min(1.0, raw_focus * self.sensitivity.get())
                    gate = self.noise_gate.get()
                    if scaled <= gate:
                        gated = 0.0
                    else:
                        gated = min(1.0, (scaled - gate) / max(0.05, 1.0 - gate))

                    is_transient = focus.startswith("Beat") or (
                        focus.startswith("Custom") and self.custom_trig_mode.get().startswith("Transient")
                    )
                    if is_transient:
                        self.target_energy = max(self.target_energy * 0.62, gated)
                    else:
                        self.target_energy = gated
        except queue.Empty:
            pass
        self.root.after(20 if self._ui_sleeping else 15, self._poll_audio)

    def _hex_rgb(self, h):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    def _gamma_led(self, rgb_tuple: tuple[int, int, int]) -> tuple[int, int, int]:
        out = []
        for c in rgb_tuple:
            n = max(0.0, min(1.0, c / 255.0))
            out.append(int(round((n ** 2.1) * 255.0)))
        return (out[0], out[1], out[2])

    def _vibrant_mix_tuple(self, a: str, b: str, t: float, scale: float) -> tuple[int, int, int]:
        t = max(0.0, min(1.0, t))
        scale = max(0.0, min(1.0, scale))
        ra, ga, ba = [c / 255.0 for c in self._hex_rgb(a)]
        rb, gb, bb = [c / 255.0 for c in self._hex_rgb(b)]
        ha, sa, va = colorsys.rgb_to_hsv(ra, ga, ba)
        hb, sb, vb = colorsys.rgb_to_hsv(rb, gb, bb)

        if va < 0.08:
            ha, sa = hb, sb
        elif sa < 0.08:
            ha = hb

        if vb < 0.08:
            hb, sb = ha, sa
        elif sb < 0.08:
            hb = ha

        dh = hb - ha
        if dh > 0.5:
            dh -= 1.0
        elif dh < -0.5:
            dh += 1.0
        h = (ha + dh * t) % 1.0
        s = sa + (sb - sa) * t
        v = (va + (vb - va) * t) * scale
        r, g, b_out = colorsys.hsv_to_rgb(h, s, v)
        return (int(round(r * 255)), int(round(g * 255)), int(round(b_out * 255)))

    def _mix_scaled_tuple(self, a, b, t, scale):
        t = max(0.0, min(1.0, t))
        scale = max(0.0, min(1.0, scale))
        aa, bb = self._hex_rgb(a), self._hex_rgb(b)
        return tuple(int((aa[i] * (1 - t) + bb[i] * t) * scale) for i in range(3))

    def _mix_scaled(self, a, b, t, scale):
        return "#%02x%02x%02x" % self._mix_scaled_tuple(a, b, t, scale)

    def _mix(self, a, b, t):
        return self._mix_scaled(a, b, t, self.brightness.get() / 100.0)

    def _freq_to_x(self, freq_hz: float, base_x: float, width: float) -> float:
        f = max(30.0, min(16000.0, freq_hz))
        norm = math.log(f / 30.0) / math.log(16000.0 / 30.0)
        return base_x + norm * width

    def _step_screen_spring_oklab(self, target_rgb: tuple[int, int, int], dt: float, smoothness_pct: float, max_k: float) -> tuple[int, int, int]:
        """
        Critically-damped 2nd-order spring smoother in perceptual OKLab space:
          - Preserves perceptual lightness and chroma during cross-fades (no dull gray midpoint
            when transitioning between Red -> Cyan or Blue -> Gold).
          - C^1 continuous velocity at 100 Hz eliminates any visible stepping.
          - Cleanly snaps to (0, 0, 0) when screen turns black so LEDs turn completely OFF.
        """
        dt = max(0.004, min(0.045, dt))
        s_norm = max(0.0, min(1.0, smoothness_pct / 100.0))
        omega = 26.0 * ((1.0 - s_norm) ** 1.15) + 3.8

        tgt_ok = _srgb_to_oklab_scalar(*target_rgb)

        for i in range(3):
            pos = self._screen_ok_pos[i]
            vel = self._screen_ok_vel[i]
            tgt = tgt_ok[i]

            accel = (omega * omega) * (tgt - pos) - (2.0 * omega) * vel
            vel += accel * dt
            pos += vel * dt

            if target_rgb == (0, 0, 0) and abs(pos) < 0.008 and abs(vel) < 0.05:
                pos = 0.0
                vel = 0.0

            self._screen_ok_pos[i] = pos
            self._screen_ok_vel[i] = vel

        if target_rgb == (0, 0, 0) and self._screen_ok_pos[0] <= 0.008:
            return (0, 0, 0)

        out = _oklab_to_srgb_scalar(
            max(0.0, min(1.0, self._screen_ok_pos[0])),
            self._screen_ok_pos[1],
            self._screen_ok_pos[2],
            max_k,
        )
        if target_rgb == (0, 0, 0) and max(out) <= 2:
            return (0, 0, 0)
        return out

    def _tick_engine(self):
        t = time.time()
        now_perf = time.perf_counter()
        dt = now_perf - self._last_tick_perf
        self._last_tick_perf = now_perf

        mode = self.mode.get()
        max_k = self.brightness.get() / 100.0
        self._ui_sleeping = bool(self.low_cpu_bg.get()) and self._is_window_minimized()

        sm = self.smoothing.get() / 100.0
        release_decay = 0.89 - (self.speed.get() / 100.0) * 0.22
        self.target_energy = max(0.0, self.target_energy * release_decay - 0.005)

        if self.target_energy >= self.smooth_energy:
            attack_alpha = max(0.52, 1.0 - sm * 0.38)
            self.smooth_energy += (self.target_energy - self.smooth_energy) * attack_alpha
        else:
            release_alpha = max(0.15, 1.0 - sm * 0.78)
            self.smooth_energy += (self.target_energy - self.smooth_energy) * release_alpha

        if self.smooth_energy < 0.008:
            self.smooth_energy = 0.0

        key_flash_e = self._get_key_flash_energy(now_perf)

        should_send_kb = False
        urgent_flash = False
        kb_rgb = self._mix_scaled_tuple(self.primary, self.secondary, 0.0, max_k)
        kb_style = self.kb_style.get()
        active_visual_energy = 0.0

        def _apply_style(e_val: float):
            e_c = float(np.clip(e_val, 0.0, 1.0))
            if kb_style.startswith("Pulse Brightness"):
                return self._gamma_led(self._vibrant_mix_tuple(self.primary, self.secondary, e_c, max_k * e_c))
            elif kb_style.startswith("Dual Punch"):
                dyn_scale = max_k * (0.20 + 0.80 * (e_c ** 0.82))
                return self._gamma_led(self._vibrant_mix_tuple(self.primary, self.secondary, e_c, dyn_scale))
            return self._vibrant_mix_tuple(self.primary, self.secondary, e_c, max_k)

        if self.kb_live_sync.get() and t >= self._test_hold_until:
            if mode == "Screen Sync":
                tgt = self._screen_target_rgb if self.screen_sync_on else (0, 0, 0)
                kb_rgb = self._step_screen_spring_oklab(tgt, dt, self.smoothing.get(), max_k)
                active_visual_energy = max(kb_rgb) / 255.0
                should_send_kb = True
            elif mode == "Smooth Gradient":
                grad_t = (math.sin(t * (0.35 + self.speed.get() / 30.0)) + 1.0) / 2.0
                kb_rgb = self._vibrant_mix_tuple(self.primary, self.secondary, grad_t, max_k)
                active_visual_energy = grad_t
                should_send_kb = True
            elif mode == "Breathing":
                pulse = (math.sin(t * (0.45 + self.speed.get() / 48.0)) + 1.0) / 2.0
                kb_rgb = self._gamma_led(self._vibrant_mix_tuple(self.primary, self.secondary, pulse, max_k * pulse))
                active_visual_energy = pulse
                should_send_kb = True
            elif mode == "Static":
                kb_rgb = self._mix_scaled_tuple(self.primary, self.secondary, 0.0, max_k)
                active_visual_energy = 1.0
                should_send_kb = True
            elif mode == "Reactive Keypress":
                active_visual_energy = key_flash_e
                kb_rgb = self._vibrant_mix_tuple(self.primary, self.secondary, active_visual_energy, max_k)
                urgent_flash = (active_visual_energy > 0.95)
                should_send_kb = True
            elif mode == "Keypress + Music Hybrid":
                audio_e = self.smooth_energy if self.audio_on else 0.0
                active_visual_energy = max(audio_e, key_flash_e)
                if key_flash_e >= audio_e:
                    kb_rgb = self._vibrant_mix_tuple(self.primary, self.secondary, key_flash_e, max_k)
                    urgent_flash = (key_flash_e > 0.95)
                else:
                    kb_rgb = _apply_style(audio_e)
                should_send_kb = True
            elif self.audio_on:
                active_visual_energy = self.smooth_energy
                kb_rgb = _apply_style(active_visual_energy)
                should_send_kb = True
            else:
                kb_rgb = self._mix_scaled_tuple(self.primary, self.secondary, 0.0, max_k)
                active_visual_energy = 0.0
                should_send_kb = True

        kb_hex = "#%02x%02x%02x" % kb_rgb

        min_interval = 0.008 if urgent_flash else (0.011 if mode == "Screen Sync" else 0.018)
        min_diff = 1 if mode == "Screen Sync" else 2
        if should_send_kb and (t - self._last_kb_send) >= min_interval:
            diff = sum(abs(kb_rgb[i] - self._last_sent_rgb[i]) for i in range(3))
            is_endpoint = (kb_rgb == (0, 0, 0)) or (active_visual_energy == 0.0) or (active_visual_energy == 1.0)
            if diff >= min_diff or (is_endpoint and kb_rgb != self._last_sent_rgb):
                self._last_kb_send = t
                self._last_sent_rgb = kb_rgb
                self._enqueue_kb(kb_hex, "Static", self.packet_fmt.get())

        if not self._ui_sleeping and (t - self._last_ui_draw) >= 0.025:
            self._last_ui_draw = t
            self._draw_ui_frame(t, mode, kb_hex, key_flash_e)

        if mode == "Static" and kb_rgb == self._last_sent_rgb:
            next_ms = 80
        elif mode == "Reactive Keypress" and key_flash_e == 0.0 and not self._key_is_held:
            next_ms = 24
        elif mode == "Screen Sync":
            next_ms = 10  # 100 Hz ultra-fluid OKLab spring interpolation
        else:
            next_ms = 16
        self.root.after(next_ms, self._tick_engine)

    def _draw_ui_frame(self, t: float, mode: str, kb_hex: str, key_flash_e: float = 0.0):
        canvas_w = max(880, self.preview.winfo_width())
        width = canvas_w - 36
        base_x = 18
        gap = width / 48
        is_audio_mode = mode in ("Spectrum", "Keypress + Music Hybrid")

        bar_x1 = canvas_w - 18
        bar_x0 = bar_x1 - 180
        self.preview.coords(self.kb_preview_swatch, bar_x0, 12, bar_x1, 32)
        self.preview.coords(self.kb_hex_text, bar_x0 - 10, 22)
        for k_idx, line_id in enumerate(self.kb_keycap_lines):
            lx = bar_x0 + 18 + k_idx * 18
            self.preview.coords(line_id, lx, 13, lx, 31)

        if t < self._test_hold_until:
            pass
        elif not self.kb_live_sync.get():
            self.preview.itemconfigure(self.kb_preview_swatch, fill="#1b2030")
            self.preview.itemconfigure(
                self.kb_hex_text,
                text="LIVE KEYBOARD OUTPUT PAUSED  [ENABLE IN ⚙ HARDWARE]"
            )
            self.preview.itemconfigure(self.hud_subtitle_text, text=f"// EFFECT: {mode.upper()}  (LIVE SYNC PAUSED)")
            if not is_audio_mode:
                return
        else:
            self.preview.itemconfigure(self.kb_preview_swatch, fill=kb_hex)
        if t < self._test_hold_until or not self.kb_live_sync.get():
            pass
        elif mode in ("Reactive Keypress", "Keypress + Music Hybrid"):
            state_tag = "HOLD" if self._key_is_held else ("FADE" if key_flash_e > 0.0 else "IDLE")
            self.preview.itemconfigure(
                self.kb_hex_text,
                text=f"LIVE KEYBOARD BAR  {kb_hex.upper()}  [{self._last_key_label} · {state_tag}]"
            )
            self.preview.itemconfigure(self.hud_subtitle_text, text=f"// EFFECT: {mode.upper()}  ({state_tag})")
        elif mode == "Screen Sync":
            if not self.screen_sync_on:
                state_tag = "PAUSED"
            elif kb_hex == "#000000":
                state_tag = "BLACKOUT OFF"
            else:
                state_tag = "CINEMA LIVE"
            self.preview.itemconfigure(
                self.kb_hex_text,
                text=f"LIVE KEYBOARD BAR  {kb_hex.upper()}  [{state_tag}]"
            )
            self.preview.itemconfigure(self.hud_subtitle_text, text=f"// EFFECT: SCREEN SYNC  ({state_tag})")
            self.screen_status.set(self._screen_status_str)
            if getattr(self, "screen_live_swatch", None) is not None and self.screen_live_swatch.winfo_exists():
                self.screen_live_swatch.configure(bg=kb_hex)
            if getattr(self, "screen_raw_swatch", None) is not None and self.screen_raw_swatch.winfo_exists():
                rr, rg, rb = self._screen_raw_rgb
                self.screen_raw_swatch.configure(bg=f"#{rr:02x}{rg:02x}{rb:02x}")
        else:
            self.preview.itemconfigure(
                self.kb_hex_text,
                text=f"LIVE KEYBOARD BAR  {kb_hex.upper()}"
            )
            self.preview.itemconfigure(self.hud_subtitle_text, text=f"// EFFECT: {mode.upper()}")

        if not is_audio_mode:
            return

        is_custom_active = self.react_to.get().startswith("Custom")
        lo_hz = self.custom_lo_hz.get()
        hi_hz = self.custom_hi_hz.get()

        if is_custom_active:
            x_lo = self._freq_to_x(lo_hz, base_x, width)
            x_hi = max(x_lo + 4.0, self._freq_to_x(hi_hz, base_x, width))
            self.preview.coords(self.custom_zone_rect, x_lo, 42, x_hi, 138)
            self.preview.coords(self.custom_lo_line, x_lo, 42, x_lo, 138)
            self.preview.coords(self.custom_hi_line, x_hi, 42, x_hi, 138)
            mid_x = max(base_x + 55, min(base_x + width - 55, 0.5 * (x_lo + x_hi)))
            self.preview.coords(self.custom_zone_lbl, mid_x, 44)
            self.preview.itemconfigure(self.custom_zone_lbl, text=f"CUSTOM: {int(lo_hz)}-{int(hi_hz)} Hz")

        sens = self.sensitivity.get()
        for i, bar in enumerate(self.bars):
            phase = i / 47.0
            raw = float(self.bands[i]) if self.audio_on else 0.04
            if mode == "Keypress + Music Hybrid":
                key_wave = key_flash_e * math.exp(-((phase - 0.5) ** 2) * 5.0)
                raw = max(raw, key_wave * 0.90)
            h = 5 + min(1.0, raw * sens) * 92

            if h >= self.peak_caps[i]:
                self.peak_caps[i] = h
            else:
                self.peak_caps[i] = max(h, self.peak_caps[i] - 3.5)

            x0 = base_x + i * gap
            bar_w = max(5, gap * 0.62)
            y0 = 138 - h
            cap_y = 138 - self.peak_caps[i] - 2
            self.preview.coords(bar, x0, y0, x0 + bar_w, 138)
            self.preview.itemconfigure(bar, fill=self._mix(self.primary, self.secondary, phase))

            band_center = 0.5 * (self.dsp.edges[i] + self.dsp.edges[i + 1])
            in_custom = is_custom_active and (lo_hz <= band_center <= hi_hz)
            self.preview.coords(self.cap_bars[i], x0, cap_y, x0 + bar_w, cap_y + 2)
            self.preview.itemconfigure(
                self.cap_bars[i],
                fill=TACTICAL_GREEN if in_custom else CYBER_CYAN
            )

        meter_vals = (
            ("BASS", self.bass_val),
            ("BEAT 1", self.beat1_val),
            ("BEAT 2", self.beat2_val),
            ("BEAT 3", self.beat3_val),
            ("VOICE", self.voice_val),
            ("CUSTOM", self.custom_val),
        )
        for name, val in meter_vals:
            if name in self.meter_bars:
                c, rect = self.meter_bars[name]
                if c.winfo_exists():
                    w = max(44, c.winfo_width())
                    c.coords(rect, 0, 0, w * min(1.0, val * sens), 7)

    def close(self):
        self.audio_on = False
        self._screen_alive = False
        self._kb_alive = False
        self._kb_event.set()
        self.key_monitor.stop()
        self.tray.stop()
        self.kb.close()
        self._save_config()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = TUFMusicRGB(root)
    root.mainloop()
