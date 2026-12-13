# TUF Music RGB (v6.2 — Universal Compatibility Edition)

**TUF Music RGB** (by **Infinite Studio**) is a lightweight Windows RGB lighting controller for **ASUS TUF Gaming** laptops with **1-click automatic setup**, **guided hardware calibration**, real-time **Music Sync**, perceptual **OKLab Cinema Screen Sync**, **Reactive Keypress**, presets, and system tray support.

---

## 1-Click Install (Recommended — No Python Needed!)

1. Download **`TUF_Music_RGB_v6.2.zip`** from [**Releases**](https://github.com/Real-InfiniteXD/TUF_MUSIC_RGB/releases/latest).
2. **Right-click the ZIP → Extract All...** (do not run `SETUP.bat` from inside the unextracted ZIP preview).
3. Double-click **`SETUP.bat`**.
   - Automatically detects real Python 3.10+ (bypasses the Windows Store stub) and **silently installs Python 3.12.10** if missing.
   - Automatically installs all dependencies (`numpy`, `soundcard`, optional `onnxruntime`, plus Microsoft Visual C++ Runtime if missing).
   - Automatically launches the **Hardware Compatibility & Calibration Wizard**, detects Windows 11 Dynamic Lighting / Armoury Crate conflicts, flashes your physical keyboard Cyan / Red / Gold, and saves the exact verified protocol for your TUF model.

---

## Supported ASUS TUF Models & Protocols (v6.2)

`TUF_Keyboard.py` includes 9 driver protocols with smart model-prioritized auto-calibration:

| Model Generation | Example Models | Protocols Supported |
| :--- | :--- | :--- |
| **TUF F15 / F17 / A15 / A17 (2019–2023)** | `FX505`, `FX705`, `FX506`, `FA506`, `FX706` (`FX706HF`), `FA706`, `FX507`, `FA507`, `FX707`, `FA707`, `FX516` | WMI Gen 1 (`0x00100056`) — Live RAM (`0xB4`), Direct Commit (`0xB3`), Dual Set+Apply (`0xB3+0xB4`) |
| **TUF A15 / A17 / F15 / F17 / A16 / F16 / A14 (2024–2026)** | `FA507U`, `FX507V`, `FA607`, `FX607`, `FA608`, `FX608`, `FA401` | WMI Gen 2 (`0x0010005A` · `0xB4`/`0xB3`) & Multi-Endpoint **ASUS Aura HID** (`VID 0x0B05`, 15 PIDs, `0x46 0x01` Dynamic Lighting release + `0x5D 0xB3/0xB5` Live Apply) |
| **Fallback / Mixed Firmware** | Older USB Aura & dual-interface models | Legacy Aura HID (`0x5A`), Universal Broadcast (All Active WMI + HID), and R↔G channel swap |

> **Note:** Budget TUF variants with **single-color** (white-only or amber-only) keyboard LEDs do not have physical RGB hardware. If your RGB keyboard doesn't respond, click **📋 Copy Diagnostic Report** in the Calibration Wizard and open a GitHub Issue.

---

## Lighting Modes

- **Music Sync (`Spectrum`):** Low-latency system loopback audio visualizer (`48 kHz`, `512`-sample hop) with isolated Bass, Beat 1 (Kick), Beat 2 (Snare), Beat 3 (Hi-Hat), Voice, and Custom Hz triggers, plus optional ONNX AI vocal enhancement.
- **Screen Sync:** `64 x 36` HALFTONE cinema color sampler with DWM fallback, perceptual **OKLab** dominant/average/vivid color extraction, adaptive scene brightness, TUF LED calibration, `100 Hz` spring smoothing, and full hardware LED blackout (`#000000`) on black screens.
- **Reactive Keypress & Hybrid Mode:** Global key hold illumination with customizable release fade (`50–2000 ms`), optionally blended with live music.
- **Ambient Modes & Tray:** Breathing, Smooth Gradient, Static Color, 10 built-in presets, custom presets, per-mode saved memory, and `0% GUI CPU` system tray hibernation.

---

## Developer Quick Start (Manual Run)

```powershell
pip install numpy soundcard onnxruntime
python TUF_Hardware_Wizard.py --launch-app
```

---

## Support

If you find TUF Music RGB useful, you can support development here: [Buy Me a Coffee](https://buymeacoffee.com/infinitexd)
