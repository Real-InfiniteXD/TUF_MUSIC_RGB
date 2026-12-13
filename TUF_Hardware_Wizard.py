import json
import os
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import messagebox

from TUF_Keyboard import (
    PACKET_FORMATS,
    TUFKeyboardController,
    disable_windows_dynamic_lighting,
    pause_asus_lighting_service,
)

APP_VERSION = "6.2"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_ICO_PATH = os.path.join(APP_DIR, "tuf_music_rgb.ico")
ICON_PNG_PATH = os.path.join(APP_DIR, "tuf_music_rgb.png")
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".tuf_music_rgb.json")
ERROR_LOG_PATH = os.path.join(os.path.expanduser("~"), ".tuf_music_rgb_error.log")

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
CYBER_CYAN = "#00e5ff"
SOLAR_AMBER = "#ffb300"
TACTICAL_GREEN = "#00e676"

TEST_CYCLE = [
    ("BRIGHT CYAN", "#00e5ff"),
    ("BRIGHT RED", "#ff1e38"),
    ("BRIGHT GOLD", "#ffb300"),
]


def _log_error(title: str, tb_text: str):
    try:
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {title}\n{tb_text}\n")
    except Exception:
        pass


class TUFHardwareWizard:
    """
    Automated Setup Hardware Compatibility & Calibration Wizard (v6.1):
      1. Scans exact laptop model, ACPI WMI handles, Aura HID endpoints, and conflicts
         (Windows 11 Dynamic Lighting / Armoury Crate LightingService).
      2. Cycles the physical keyboard through Cyan -> Red -> Gold using model-prioritized protocols.
      3. Saves the verified working protocol & R/G swap flag directly to ~/.tuf_music_rgb.json
         so TUF Music RGB works on first launch with zero manual tweaking.
    """

    def __init__(self, root: tk.Tk, launch_app_on_finish: bool = False):
        self.root = root
        self.launch_app_on_finish = launch_app_on_finish
        self.root.title(f"TUF Music RGB v{APP_VERSION} — Hardware Compatibility Setup")
        self.root.geometry("760x620")
        self.root.minsize(680, 560)
        self.root.configure(bg=BG_APP)
        self.root.report_callback_exception = self._on_tk_exception

        self._apply_icon()

        self.kb = TUFKeyboardController()
        self.diag: dict = {}
        self.candidates: list[str] = list(PACKET_FORMATS[1:])
        self.cand_idx = 0
        self.swap_rg = False
        self.color_idx = 0
        self.cycling = False
        self.alive = True
        self.saved_ok = False

        self.model_var = tk.StringVar(value="Scanning laptop model & ASUS controllers...")
        self.iface_var = tk.StringVar(value="Checking ACPI WMI (0x00100056 / 0x0010005A) & Aura HID (0x0B05)...")
        self.proto_title_var = tk.StringVar(value="Preparing compatibility test...")
        self.proto_detail_var = tk.StringVar(value="Please wait a moment...")
        self.color_name_var = tk.StringVar(value="STANDBY")
        self.send_log_var = tk.StringVar(value="")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Start hardware scan AFTER mainloop starts so Tk callbacks are guaranteed safe
        self.root.after(80, lambda: threading.Thread(target=self._run_initial_scan, daemon=True).start())

    def _on_tk_exception(self, exc, val, tb):
        tb_text = "".join(traceback.format_exception(exc, val, tb))
        _log_error("Wizard Tkinter Exception", tb_text)
        try:
            messagebox.showerror(
                "Calibration Wizard Error",
                f"An unexpected error occurred:\n{val}\n\nDetails were saved to:\n{ERROR_LOG_PATH}"
            )
        except Exception:
            pass

    def _apply_icon(self):
        try:
            if os.path.isfile(ICON_ICO_PATH):
                self.root.iconbitmap(default=ICON_ICO_PATH)
        except Exception:
            pass
        try:
            if os.path.isfile(ICON_PNG_PATH):
                self._icon_img = tk.PhotoImage(file=ICON_PNG_PATH)
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            self._icon_img = None

    def _build_ui(self):
        # Top Header
        hdr = tk.Frame(self.root, bg=BG_HEADER, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        hdr.pack(fill="x", padx=18, pady=(12, 8))
        tk.Frame(hdr, bg=ACCENT_RED, width=5).pack(side="left", fill="y")

        hdr_in = tk.Frame(hdr, bg=BG_HEADER, padx=12, pady=8)
        hdr_in.pack(side="left", fill="x", expand=True)
        tk.Label(
            hdr_in,
            text=f"TUF MUSIC RGB v{APP_VERSION}  —  AUTOMATIC HARDWARE CALIBRATION",
            bg=BG_HEADER, fg=TEXT_PRIMARY, font=("Segoe UI", 11, "bold")
        ).pack(anchor="w")
        tk.Label(
            hdr_in,
            text="Detects your exact ASUS TUF controller, resolves conflicts, and locks in the best RGB driver automatically.",
            bg=BG_HEADER, fg=TEXT_SECONDARY, font=("Segoe UI", 8)
        ).pack(anchor="w", pady=(1, 0))

        # System Info Card
        sys_card = tk.Frame(self.root, bg=BG_CARD, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        sys_card.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(sys_card, text="1. DETECTED HARDWARE & SYSTEM STATUS", bg=BG_CARD, fg=CYBER_CYAN, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(sys_card, textvariable=self.model_var, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 9, "bold"), justify="left").pack(anchor="w", pady=(4, 1))
        tk.Label(sys_card, textvariable=self.iface_var, bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8), justify="left", wraplength=690).pack(anchor="w")

        # Dynamic Conflict Banner (hidden until conflicts are found; packed strictly before self.cal_card)
        self.conflict_frame = tk.Frame(self.root, bg="#261c08", padx=12, pady=8, highlightthickness=1, highlightbackground=SOLAR_AMBER)
        self.conflict_lbl = tk.Label(
            self.conflict_frame, text="", bg="#261c08", fg=SOLAR_AMBER,
            font=("Segoe UI", 8, "bold"), justify="left", wraplength=500
        )
        self.conflict_lbl.pack(side="left", fill="x", expand=True)
        self.conflict_btns = tk.Frame(self.conflict_frame, bg="#261c08")
        self.conflict_btns.pack(side="right", padx=(8, 0))

        # Live Calibration Card (stored on self so conflict_frame packs before it reliably!)
        self.cal_card = tk.Frame(self.root, bg=BG_CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=BORDER_ACCENT)
        self.cal_card.pack(fill="both", expand=True, padx=18, pady=(0, 8))

        tk.Label(self.cal_card, text="2. LIVE PHYSICAL KEYBOARD TEST", bg=BG_CARD, fg=ACCENT_RED, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(self.cal_card, textvariable=self.proto_title_var, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(3, 1))
        tk.Label(self.cal_card, textvariable=self.proto_detail_var, bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 8)).pack(anchor="w")

        # Big Color Preview Strip
        preview_box = tk.Frame(self.cal_card, bg=BG_PANEL_ALT, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        preview_box.pack(fill="x", pady=(10, 6))

        self.swatch = tk.Label(
            preview_box, text="  LIVE SIGNAL  ", bg="#00e5ff", fg="#08090d",
            font=("Segoe UI", 9, "bold"), width=18, pady=9
        )
        self.swatch.pack(side="left")

        info_r = tk.Frame(preview_box, bg=BG_PANEL_ALT, padx=12)
        info_r.pack(side="left", fill="x", expand=True)
        tk.Label(
            info_r, text="LOOK AT YOUR LAPTOP KEYBOARD RIGHT NOW:",
            bg=BG_PANEL_ALT, fg=TEXT_MUTED, font=("Segoe UI", 7, "bold")
        ).pack(anchor="w")
        tk.Label(
            info_r, textvariable=self.color_name_var,
            bg=BG_PANEL_ALT, fg=TEXT_PRIMARY, font=("Segoe UI", 11, "bold")
        ).pack(anchor="w", pady=(1, 1))
        tk.Label(
            info_r, textvariable=self.send_log_var,
            bg=BG_PANEL_ALT, fg=TACTICAL_GREEN, font=("Segoe UI", 8)
        ).pack(anchor="w")

        tk.Label(
            self.cal_card,
            text="Tip: Make sure keyboard brightness isn't at 0% (press Fn + Up Arrow on your laptop).",
            bg=BG_CARD, fg=TEXT_MUTED, font=("Segoe UI", 8, "italic")
        ).pack(anchor="w", pady=(0, 8))

        # Decision Buttons
        btn_row1 = tk.Frame(self.cal_card, bg=BG_CARD)
        btn_row1.pack(fill="x", pady=(2, 6))

        self.yes_btn = tk.Button(
            btn_row1,
            text="✔  YES — My Keys Are Flashing Cyan / Red / Gold!",
            command=self._confirm_working,
            bg="#0d6e3a", fg="white", activebackground=TACTICAL_GREEN, activeforeground="#08090d",
            relief="flat", pady=9, font=("Segoe UI", 10, "bold"), cursor="hand2", state="disabled"
        )
        self.yes_btn.pack(fill="x")

        btn_row2 = tk.Frame(self.cal_card, bg=BG_CARD)
        btn_row2.pack(fill="x", pady=(2, 0))

        self.next_btn = tk.Button(
            btn_row2,
            text="↻  No — Try Next Protocol",
            command=self._try_next_protocol,
            bg=ACCENT_RED, fg="white", activebackground=ACCENT_RED_DARK, activeforeground="white",
            relief="flat", padx=14, pady=7, font=("Segoe UI", 9, "bold"), cursor="hand2", state="disabled"
        )
        self.next_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.swap_btn = tk.Button(
            btn_row2,
            text="⇄  Colors Changed, But Red & Green Swapped",
            command=self._toggle_swap_rg,
            bg=BG_INPUT, fg=SOLAR_AMBER, activebackground=BORDER_ACCENT, activeforeground=SOLAR_AMBER,
            relief="flat", padx=12, pady=7, font=("Segoe UI", 8, "bold"),
            highlightthickness=1, highlightbackground=SOLAR_AMBER, cursor="hand2", state="disabled"
        )
        self.swap_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # Bottom Footer Bar
        footer = tk.Frame(self.root, bg=BG_APP)
        footer.pack(fill="x", padx=18, pady=(0, 12))

        tk.Button(
            footer, text="📋 Copy Diagnostic Report (For Support)",
            command=self._copy_diagnostics,
            bg=BG_CARD, fg=CYBER_CYAN, activebackground=BG_INPUT, activeforeground=CYBER_CYAN,
            relief="flat", padx=12, pady=5, font=("Segoe UI", 8, "bold"),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, cursor="hand2"
        ).pack(side="left")

        tk.Button(
            footer, text="Skip & Open App Anyway →",
            command=self._skip_and_open,
            bg=BG_CARD, fg=TEXT_SECONDARY, activebackground=BG_INPUT, activeforeground=TEXT_PRIMARY,
            relief="flat", padx=12, pady=5, font=("Segoe UI", 8, "bold"),
            highlightthickness=1, highlightbackground=BORDER_SUBTLE, cursor="hand2"
        ).pack(side="right")

    def _run_initial_scan(self):
        try:
            diag = self.kb.get_system_diagnostics()
            cands = self.kb.get_calibration_candidates(diag)
        except Exception as e:
            _log_error("Initial Hardware Scan Error", traceback.format_exc())
            diag = {
                "model": "Unknown",
                "bios": "Unknown",
                "is_admin": False,
                "wmi_ok": False,
                "wmi_path": "None",
                "wmi_gen1_present": False,
                "wmi_gen2_present": False,
                "hid_devices": [],
                "dynamic_lighting_on": False,
                "conflicting_apps": [],
                "scan_error": str(e),
            }
            cands = list(PACKET_FORMATS[1:])

        self.diag = diag
        self.candidates = cands if cands else list(PACKET_FORMATS[1:])
        self.cand_idx = 0
        if self.alive:
            try:
                self.root.after(0, self._apply_scan_results)
            except Exception:
                pass

    def _apply_scan_results(self):
        if not self.alive:
            return
        d = self.diag
        admin_tag = "ADMIN ✔" if d.get("is_admin") else "STANDARD USER"
        self.model_var.set(f"Model: {d.get('model', 'Unknown')}   |   BIOS: {d.get('bios', 'Unknown')}   |   {admin_tag}")

        parts = []
        if d.get("wmi_ok"):
            g1 = "Gen1(0x56) ✔" if d.get("wmi_gen1_present") else "Gen1(0x56) —"
            g2 = "Gen2(0x5A) ✔" if d.get("wmi_gen2_present") else "Gen2(0x5A) —"
            parts.append(f"ACPI {d.get('wmi_path')}: {g1}, {g2}")
        else:
            parts.append("ACPI WMI: Not detected (install ASUS System Control Interface v3 or run as Admin)")

        hids = d.get("hid_devices") or []
        if hids:
            hid_txt = ", ".join(sorted({f"{h['pid']}({h['usage_page']})" for h in hids}))
            parts.append(f"Aura HID: {hid_txt}")
        else:
            parts.append("Aura HID: None detected")

        self.iface_var.set("   •   ".join(parts))

        # Render conflict banner safely (never crashes if conflicts exist!)
        self._render_conflicts()

        # Enable controls and start live cycling on candidate #1
        self.yes_btn.configure(state="normal")
        self.next_btn.configure(state="normal")
        self.swap_btn.configure(state="normal")
        self.cycling = True
        self._update_protocol_labels()
        self._cycle_tick()

    def _render_conflicts(self):
        for w in self.conflict_btns.winfo_children():
            w.destroy()
        self.conflict_frame.pack_forget()

        warnings = []
        dyn_on = bool(self.diag.get("dynamic_lighting_on"))
        apps = self.diag.get("conflicting_apps") or []

        if dyn_on:
            warnings.append("Windows 11 Dynamic Lighting is ON (can block Aura HID colors on newer TUF models).")
            tk.Button(
                self.conflict_btns, text="Fix: Disable Dynamic Lighting",
                command=self._fix_dynamic_lighting,
                bg=SOLAR_AMBER, fg="#08090d", relief="flat", padx=10, pady=4,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="top", fill="x", pady=(0, 4))

        if any("LightingService" in a for a in apps):
            warnings.append("ASUS Armoury Crate LightingService is running (may override keyboard colors).")
            tk.Button(
                self.conflict_btns, text="Fix: Stop LightingService",
                command=self._fix_lighting_service,
                bg=ACCENT_RED, fg="white", relief="flat", padx=10, pady=4,
                font=("Segoe UI", 8, "bold"), cursor="hand2"
            ).pack(side="top", fill="x")
        elif apps:
            warnings.append(f"Other RGB controller running: {', '.join(apps)} (close it if keys flicker).")

        if warnings:
            self.conflict_lbl.configure(text="⚠ COMPATIBILITY NOTICE:\n" + "\n".join(f"• {w}" for w in warnings))
            self.conflict_frame.pack(fill="x", padx=18, pady=(0, 8), before=self.cal_card)

    def _fix_dynamic_lighting(self):
        ok, msg = disable_windows_dynamic_lighting()
        if ok:
            self.diag["dynamic_lighting_on"] = False
            self._render_conflicts()
            messagebox.showinfo("Fixed", msg + "\n\nNow watch your keyboard — try testing again!")
        else:
            messagebox.showwarning("Could Not Change Automatically", msg + "\n\nOpen Windows Settings → Personalization → Dynamic Lighting and turn it OFF.")

    def _fix_lighting_service(self):
        ok, msg = pause_asus_lighting_service()
        if ok:
            self.diag["conflicting_apps"] = [a for a in self.diag.get("conflicting_apps", []) if "LightingService" not in a]
            self._render_conflicts()
            messagebox.showinfo("Service Paused", msg + "\n\nNow watch your keyboard — try testing again!")
        else:
            messagebox.showwarning("Admin Needed", f"{msg}\n\nTip: Run SETUP.bat as Administrator or set Armoury Crate Lighting to Static.")

    def _current_protocol(self) -> str:
        if not self.candidates:
            return PACKET_FORMATS[1]
        return self.candidates[self.cand_idx % len(self.candidates)]

    def _update_protocol_labels(self):
        proto = self._current_protocol()
        total = len(self.candidates)
        num = (self.cand_idx % total) + 1
        swap_txt = "  [R↔G SWAPPED]" if self.swap_rg else ""
        self.proto_title_var.set(f"Testing Protocol {num} of {total}:  {proto}{swap_txt}")
        self.proto_detail_var.set(
            "Automatically ranked for your laptop model. If your keyboard is NOT changing colors, click 'No — Try Next Protocol'."
        )
        self.next_btn.configure(text=f"↻  No — Try Next Protocol ({num}/{total})")

    def _cycle_tick(self):
        if not self.alive or not self.cycling:
            return
        name, hex_c = TEST_CYCLE[self.color_idx % len(TEST_CYCLE)]
        self.color_idx += 1
        proto = self._current_protocol()
        swap = self.swap_rg

        fg_col = "#08090d" if hex_c in ("#00e5ff", "#ffb300") else "#ffffff"
        self.swatch.configure(bg=hex_c, fg=fg_col, text=f"  {name}  ")
        self.color_name_var.set(f"Flashing: {name} ({hex_c.upper()})")

        def _send():
            ok, msg = self.kb.set_color(hex_c, "Static", proto, swap_rg=swap)
            if self.alive:
                try:
                    self.root.after(0, lambda m=msg, o=ok: self.send_log_var.set(
                        f"Driver Response: {m}" if o else f"Driver Note: {m}"
                    ))
                except Exception:
                    pass

        threading.Thread(target=_send, daemon=True).start()
        if self.alive:
            self.root.after(900, self._cycle_tick)

    def _try_next_protocol(self):
        self.cand_idx = (self.cand_idx + 1) % max(1, len(self.candidates))
        self.swap_rg = False
        self.color_idx = 0
        self._update_protocol_labels()
        if self.cand_idx == 0:
            messagebox.showinfo(
                "All Protocols Checked",
                "We cycled through every compatible ASUS TUF WMI & Aura HID protocol.\n\n"
                "If your keyboard still did not change color:\n"
                "1. Press Fn + Up Arrow to make sure keyboard brightness isn't 0%.\n"
                "2. Verify your laptop has an RGB keyboard (some TUF models have white-only or amber-only LEDs).\n"
                "3. Disable Windows Dynamic Lighting or close Armoury Crate Aura.\n"
                "4. Click 'Copy Diagnostic Report' and share it on GitHub Issues so we can add your exact model!"
            )

    def _toggle_swap_rg(self):
        self.swap_rg = not self.swap_rg
        self._update_protocol_labels()
        messagebox.showinfo(
            "R ↔ G Channel Swapped",
            "Red and Green channels are now swapped for your keyboard.\n"
            "Watch your keys for 2 seconds — if Cyan / Red / Gold now match the box on screen, click YES!"
        )

    def _save_calibrated_config(self, packet_fmt: str, swap_rg: bool):
        cfg = {}
        if os.path.isfile(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            except Exception:
                cfg = {}
        cfg["packet_fmt"] = packet_fmt
        cfg["swap_rg"] = bool(swap_rg)
        cfg["calibrated_model"] = self.diag.get("model", "Unknown")
        cfg["setup_completed"] = True
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except Exception as e:
            messagebox.showerror("Save Error", f"Could not save config to {CONFIG_PATH}: {e}")

    def _confirm_working(self):
        self.cycling = False
        proto = self._current_protocol()
        self._save_calibrated_config(proto, self.swap_rg)
        self.saved_ok = True
        self.kb.set_color("#00e676", "Static", proto, swap_rg=self.swap_rg)
        messagebox.showinfo(
            "Hardware Calibrated!",
            f"Saved verified hardware configuration for {self.diag.get('model', 'your ASUS TUF')}:\n\n"
            f"• Protocol: {proto}\n"
            f"• Swap R↔G: {'Yes' if self.swap_rg else 'No'}\n\n"
            "Your keyboard is 100% ready for TUF Music RGB!"
        )
        self._finish_and_maybe_launch()

    def _copy_diagnostics(self):
        report = {
            "app_version": APP_VERSION,
            "diagnostics": self.diag,
            "tested_candidates": self.candidates,
            "selected_protocol": self._current_protocol(),
            "swap_rg": self.swap_rg,
        }
        txt = json.dumps(report, indent=2)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            self.root.update()
            messagebox.showinfo(
                "Diagnostics Copied",
                "Hardware diagnostic report copied to your clipboard!\n\n"
                "You can paste it directly into a GitHub Issue on Real-InfiniteXD/TUF_MUSIC_RGB for model support."
            )
        except Exception:
            messagebox.showinfo("Diagnostic Report", txt[:1500])

    def _skip_and_open(self):
        self.cycling = False
        if not os.path.isfile(CONFIG_PATH):
            self._save_calibrated_config(PACKET_FORMATS[0], False)
        self._finish_and_maybe_launch()

    def _finish_and_maybe_launch(self):
        self.alive = False
        self.kb.close()
        self.root.destroy()
        if self.launch_app_on_finish:
            app_script = os.path.join(APP_DIR, "TUF_Music_RGB.py")
            if os.path.isfile(app_script):
                exe = sys.executable
                if exe.lower().endswith("python.exe"):
                    pyw = exe[:-10] + "pythonw.exe"
                    if os.path.isfile(pyw):
                        exe = pyw
                try:
                    subprocess.Popen([exe, app_script], cwd=APP_DIR)
                except Exception as e:
                    _log_error("Launch Main App Failed", str(e))

    def _on_close(self):
        self.alive = False
        self.cycling = False
        self.kb.close()
        self.root.destroy()


def run_wizard(launch_app_on_finish: bool = False):
    try:
        root = tk.Tk()
        TUFHardwareWizard(root, launch_app_on_finish=launch_app_on_finish)
        root.mainloop()
    except Exception:
        _log_error("Wizard Fatal Startup Error", traceback.format_exc())
        raise


if __name__ == "__main__":
    launch_after = "--launch-app" in sys.argv
    run_wizard(launch_app_on_finish=launch_after)
