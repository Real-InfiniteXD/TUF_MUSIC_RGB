import ctypes
from ctypes import wintypes
import platform
import struct
import subprocess
import sys
import threading

IS_WINDOWS = (sys.platform == "win32")

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

IOCTL_ATKACPI_METHOD = 0x0022240C

# ASUS TUF / Gaming WMI Device IDs
# Safety guarantee: 0x00100057 (TUF_KB_STATE boot/sleep flags) is NEVER written.
ASUS_WMI_DEVID_TUF_RGB_MODE = 0x00100056   # TUF RGB Gen 1 (FX505/705/506/706/706HF/507/707, FA506/706/507/707, Dash F15)
ASUS_WMI_DEVID_TUF_RGB_MODE2 = 0x0010005A  # TUF RGB Gen 2 (2024-2026 TUF A15/A17/F15/F17/A16/F16/A14)

DEVICE_PATHS = [
    r"\\.\ATKACPI",
    r"\\.\ASUSOptimization",
    r"\\.\ASUSSystemControlInterface",
    r"\\.\ASUSSystemControlInterfaceV3",
    r"\\.\ASUSACPI",
]

# ASUS Aura HID (USB / I2C-HID ITE5570 / ITE8910 / ITE51368 on TUF A16/F16/A14 & ROG/Gaming models)
ASUS_VENDOR_ID = 0x0B05
ASUS_AURA_USAGE_PAGE = 0xFF31
ASUS_LAMPARRAY_USAGE_PAGE = 0x0059
ASUS_TUF_HID_PIDS = {
    0x1854, 0x1866, 0x1869, 0x186C, 0x1876,
    0x18C6, 0x18C7, 0x193B, 0x19B6, 0x19B7,
    0x1A30, 0x1A31, 0x1B30, 0x1B31, 0x1C30,
}

MODE_MAP = {
    "Static": 0,
    "Breathing": 1,
    "Color Cycle": 2,
    "Strobing": 3,
}

PACKET_FORMATS = [
    "Auto-Detect (Smart Model Match)",
    "WMI Gen 1 — Live RAM (0x00100056 · 0xB4)",
    "WMI Gen 1 — Direct Commit (0x00100056 · 0xB3)",
    "WMI Gen 1 — Dual Set+Apply (0x00100056 · 0xB3+0xB4)",
    "WMI Gen 2 — Live RAM (0x0010005A · 0xB4)",
    "WMI Gen 2 — Direct Commit (0x0010005A · 0xB3)",
    "ASUS Aura HID — Live Apply (0x5D · 0xB3+0xB5)",
    "ASUS Aura HID — Commit (0x5D · 0xB3+0xB4)",
    "ASUS Aura HID — Legacy (0x5A · 0xB3+0xB5)",
    "Universal Broadcast (All Active WMI + HID)",
]

# Map legacy v5.x saved format strings cleanly to v6.0 protocol names
LEGACY_FORMAT_MAP = {
    "Auto-Detect (All TUF Models — Live RAM)": PACKET_FORMATS[0],
    "WMI 0x00100056 (TUF Gen 1 / FX706HF — Live RAM)": PACKET_FORMATS[1],
    "WMI 0x00100056 (Save to EC: 0xB3)": PACKET_FORMATS[2],
    "WMI 0x0010005A (TUF Gen 2 / 2024+ — Live RAM)": PACKET_FORMATS[4],
    "WMI 0x0010005A (Save to EC: 0xB3)": PACKET_FORMATS[5],
    "ASUS Aura HID (I2C/USB 0x0B05 — TUF A16/F16/A14)": PACKET_FORMATS[6],
}


def normalize_packet_format(fmt: str | None) -> str:
    if not fmt:
        return PACKET_FORMATS[0]
    if fmt in PACKET_FORMATS:
        return fmt
    if fmt in LEGACY_FORMAT_MAP:
        return LEGACY_FORMAT_MAP[fmt]
    return PACKET_FORMATS[0]


if IS_WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.WriteFile.argtypes = [
        wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID
    ]
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
else:
    kernel32 = None


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", _GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.POINTER(wintypes.ULONG)),
    ]


class _HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.ULONG),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class _HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


def get_laptop_model_info() -> dict:
    """Reads exact laptop model, manufacturer, and BIOS version from Windows registry (instant, no subprocess)."""
    info = {
        "manufacturer": "Unknown",
        "model": "Unknown",
        "bios": "Unknown",
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
    }
    if not IS_WINDOWS:
        return info
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            for reg_name, dict_key in (
                ("SystemManufacturer", "manufacturer"),
                ("SystemProductName", "model"),
                ("BIOSVersion", "bios"),
            ):
                try:
                    val, _ = winreg.QueryValueEx(key, reg_name)
                    if val:
                        info[dict_key] = str(val).strip()
                except OSError:
                    pass
    except Exception:
        pass
    return info


def is_windows_dynamic_lighting_enabled() -> bool:
    """Returns True if Windows 11 Dynamic Lighting is enabled (known to block ASUS Aura HID on 2024-2026 TUF)."""
    if not IS_WINDOWS:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Lighting") as key:
            val, _ = winreg.QueryValueEx(key, "AmbientLightingEnabled")
            return bool(int(val) == 1)
    except Exception:
        return False


def disable_windows_dynamic_lighting() -> tuple[bool, str]:
    """Disables Windows 11 Dynamic Lighting in current-user registry so ASUS Aura HID responds directly."""
    if not IS_WINDOWS:
        return False, "Windows only"
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Lighting") as key:
            winreg.SetValueEx(key, "AmbientLightingEnabled", 0, winreg.REG_DWORD, 0)
        return True, "Windows Dynamic Lighting disabled for current user."
    except Exception as e:
        return False, f"Could not update Dynamic Lighting setting: {e}"


def detect_conflicting_rgb_apps() -> list[str]:
    """Detects running ASUS/RGB background services that may overwrite keyboard colors."""
    if not IS_WINDOWS:
        return []
    targets = {
        "lightingservice.exe": "ASUS Armoury Crate LightingService",
        "aurawallpaperservice.exe": "ASUS Aura Wallpaper Service",
        "armourycrate.usersessionhelper.exe": "ASUS Armoury Crate Session Helper",
        "ghelper.exe": "G-Helper",
        "openrgb.exe": "OpenRGB",
    }
    found = []
    try:
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
            creationflags=cf,
            timeout=3,
        ).decode("utf-8", errors="ignore").lower()
        for proc, label in targets.items():
            if proc in out:
                found.append(label)
    except Exception:
        pass
    return found


def pause_asus_lighting_service() -> tuple[bool, str]:
    """Stops ASUS Armoury Crate LightingService temporarily so it stops overriding keyboard RGB."""
    if not IS_WINDOWS:
        return False, "Windows only"
    try:
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["sc", "stop", "LightingService"],
            capture_output=True,
            text=True,
            creationflags=cf,
            timeout=5,
        )
        if res.returncode == 0 or "1062" in (res.stdout + res.stderr):
            return True, "ASUS LightingService stopped."
        return False, (res.stdout + res.stderr).strip()[:120] or f"Exit code {res.returncode}"
    except Exception as e:
        return False, str(e)[:100]


def _enumerate_asus_aura_hid_devices() -> list[dict]:
    """
    Enumerates ALL ASUS (VID 0x0B05) Aura Backlight HID endpoints (UsagePage 0xFF31 or known TUF/ROG PIDs).
    Many ASUS laptops expose multiple VID_0B05 endpoints (hotkeys vs RGB); enumerating all ensures
    lighting packets reach the actual LED controller endpoint.
    """
    if not IS_WINDOWS or kernel32 is None:
        return []
    devices: list[dict] = []
    try:
        hid = ctypes.WinDLL("hid")
        setupapi = ctypes.WinDLL("setupapi")

        hid_guid = _GUID()
        hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
        hid.HidD_GetHidGuid(ctypes.byref(hid_guid))

        setupapi.SetupDiGetClassDevsW.argtypes = [
            ctypes.POINTER(_GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
        ]
        setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
        setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, ctypes.POINTER(_GUID),
            wintypes.DWORD, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA)
        ]
        setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
        setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA),
            wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID
        ]
        setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
        setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

        hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(_HIDD_ATTRIBUTES)]
        hid.HidD_GetAttributes.restype = wintypes.BOOLEAN
        hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.LPVOID)]
        hid.HidD_GetPreparsedData.restype = wintypes.BOOLEAN
        hid.HidD_FreePreparsedData.argtypes = [wintypes.LPVOID]
        hid.HidP_GetCaps.argtypes = [wintypes.LPVOID, ctypes.POINTER(_HIDP_CAPS)]
        hid.HidP_GetCaps.restype = wintypes.LONG

        DIGCF_PRESENT = 0x02
        DIGCF_DEVICEINTERFACE = 0x10
        dev_info = setupapi.SetupDiGetClassDevsW(
            ctypes.byref(hid_guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
        )
        if not dev_info or dev_info == INVALID_HANDLE_VALUE:
            return []

        seen_paths: set[str] = set()
        try:
            idx = 0
            if_data = _SP_DEVICE_INTERFACE_DATA()
            if_data.cbSize = ctypes.sizeof(_SP_DEVICE_INTERFACE_DATA)

            while setupapi.SetupDiEnumDeviceInterfaces(dev_info, None, ctypes.byref(hid_guid), idx, ctypes.byref(if_data)):
                idx += 1
                req_size = wintypes.DWORD(0)
                setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(if_data), None, 0, ctypes.byref(req_size), None)
                if req_size.value <= 4:
                    continue

                buf = ctypes.create_string_buffer(req_size.value)
                cb_detail = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                struct.pack_into("<I", buf, 0, cb_detail)

                if not setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(if_data), buf, req_size.value, None, None):
                    continue

                dev_path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                low_path = dev_path.lower()
                if "vid_0b05" not in low_path or low_path in seen_paths:
                    continue
                seen_paths.add(low_path)

                h = kernel32.CreateFileW(
                    dev_path,
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    0,
                    None
                )
                if not h or h == INVALID_HANDLE_VALUE:
                    continue

                try:
                    attrs = _HIDD_ATTRIBUTES()
                    attrs.Size = ctypes.sizeof(_HIDD_ATTRIBUTES)
                    if hid.HidD_GetAttributes(h, ctypes.byref(attrs)) and attrs.VendorID == ASUS_VENDOR_ID:
                        ppd = wintypes.LPVOID()
                        if hid.HidD_GetPreparsedData(h, ctypes.byref(ppd)):
                            try:
                                caps = _HIDP_CAPS()
                                if hid.HidP_GetCaps(ppd, ctypes.byref(caps)) >= 0:
                                    feat_len = max(16, int(caps.FeatureReportByteLength or 64))
                                    out_len = max(16, int(caps.OutputReportByteLength or 64))
                                    up = int(caps.UsagePage)
                                    pid = int(attrs.ProductID)
                                    is_aura_page = (up == ASUS_AURA_USAGE_PAGE)
                                    is_known_pid = (pid in ASUS_TUF_HID_PIDS)
                                    is_lamp_page = (up == ASUS_LAMPARRAY_USAGE_PAGE)
                                    if is_aura_page or (is_known_pid and up >= 0xFF00) or is_lamp_page:
                                        prio = 0 if (is_aura_page and is_known_pid) else (
                                            1 if is_aura_page else (2 if is_known_pid else 3)
                                        )
                                        devices.append({
                                            "prio": prio,
                                            "path": dev_path,
                                            "pid": pid,
                                            "usage_page": up,
                                            "usage": int(caps.Usage),
                                            "feat_len": feat_len,
                                            "out_len": out_len,
                                        })
                            finally:
                                hid.HidD_FreePreparsedData(ppd)
                finally:
                    kernel32.CloseHandle(h)
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(dev_info)

        devices.sort(key=lambda d: (d["prio"], -d["feat_len"]))
        return devices
    except Exception:
        return []


def encode_wmi_rgb_payload(dev_id: int, r: int, g: int, b: int, mode_id: int, cmd_byte: int = 0xB4) -> bytes:
    """Packs the 12-byte ATKACPI DEVS payload for ASUS TUF WMI RGB (0x00100056 / 0x0010005A)."""
    ctrl1 = (cmd_byte & 0xFF) | ((mode_id & 0xFF) << 8) | ((r & 0xFF) << 16) | ((g & 0xFF) << 24)
    ctrl2 = (b & 0xFF) | (0xEB << 8)
    return struct.pack("<III", dev_id, ctrl1, ctrl2)


def encode_aura_hid_color_packet(r: int, g: int, b: int, mode_id: int, report_id: int = 0x5D) -> bytes:
    """Builds the ASUS Aura HID color frame (0x5D or legacy 0x5A)."""
    return bytes([
        report_id & 0xFF,
        0xB3,
        0x00,
        mode_id & 0xFF,
        r & 0xFF,
        g & 0xFF,
        b & 0xFF,
        0xEB,
        0x00,
        0x00,
        0x00,
        0x00,
        0x00,
    ])


class TUFKeyboardController:
    """
    Universal ASUS TUF Gaming RGB Keyboard Controller (v6.0):
      1. WMI Gen 1 (0x00100056): FX505/705/506/706/706HF/507/707, FA506/706/507/707, Dash F15
         with support for Live RAM (0xB4), Direct Commit (0xB3), and Dual Set+Apply (0xB3+0xB4).
      2. WMI Gen 2 (0x0010005A): 2024-2026 TUF Gaming A15/A17/F15/F17/A16/F16/A14 models
         with Live RAM (0xB4) and Direct Commit (0xB3).
      3. ASUS Aura HID (VID 0x0B05 / UsagePage 0xFF31 & LampArray 0x0059):
         Multi-endpoint I2C-HID / USB-HID support for TUF A16 (FA607/FA608), F16 (FX607/FX608),
         A14 (FA401), ITE5570/8910, and ROG controllers, including:
           - Windows Dynamic Lighting / LampArray release handshake (0x46 0x01)
           - Aura autonomous mode (0x5D 0xBD 0x01) & ASUS Tech.Inc. init signature
           - Instant apply (0x5D 0xB5), EC commit (0x5D 0xB4), and legacy 0x5A report IDs.
      4. Universal Broadcast mode: writes simultaneously to all active detected WMI & HID controllers.
    Safety: 0x00100057 is NEVER written.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._handle = None
        self._dev_path = None
        self._hid_endpoints: list[dict] = []
        self._hid_initialized = False
        self._hid_dll = None
        self._auto_protocol = None
        self._detected_label = "Auto-Detect Ready (All TUF Models)"
        self._model_info = get_laptop_model_info()

    def _open_wmi_device(self) -> tuple[bool, str]:
        if not IS_WINDOWS or kernel32 is None:
            return False, "Non-Windows platform"
        if self._handle and self._handle != INVALID_HANDLE_VALUE:
            return True, f"Connected ({self._dev_path})"

        errors = []
        for path in DEVICE_PATHS:
            for access in (GENERIC_READ | GENERIC_WRITE, GENERIC_READ):
                h = kernel32.CreateFileW(
                    path,
                    access,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    0,
                    None
                )
                if h and h != INVALID_HANDLE_VALUE:
                    self._handle = h
                    self._dev_path = path
                    return True, f"Connected ({path})"
                err = ctypes.get_last_error()
                errors.append(f"{path}=err{err}")

        return False, "No ACPI handle: " + ", ".join(errors[:3])

    def _query_dsts(self, dev_id: int) -> tuple[bool, int]:
        ok, _ = self._open_wmi_device()
        if not ok:
            return False, 0

        payload = struct.pack("<I", dev_id)
        in_buf = struct.pack("<4sI", b"DSTS", len(payload)) + payload
        in_arr = ctypes.create_string_buffer(in_buf, len(in_buf))
        out_arr = ctypes.create_string_buffer(1024)
        bytes_ret = wintypes.DWORD(0)

        success = kernel32.DeviceIoControl(
            self._handle,
            IOCTL_ATKACPI_METHOD,
            in_arr,
            len(in_buf),
            out_arr,
            1024,
            ctypes.byref(bytes_ret),
            None
        )
        if not success or bytes_ret.value < 4:
            return False, 0

        val = struct.unpack_from("<I", out_arr.raw, 0)[0]
        present = bool(val & 0x00010000) or (val not in (0, 0xFFFFFFFF, 0xFFFFFFFE))
        return present, val

    def _send_raw_devs(self, payload_bytes: bytes) -> tuple[bool, int, str]:
        ok, msg = self._open_wmi_device()
        if not ok:
            return False, 0, msg

        in_buf = struct.pack("<4sI", b"DEVS", len(payload_bytes)) + payload_bytes
        in_arr = ctypes.create_string_buffer(in_buf, len(in_buf))
        out_arr = ctypes.create_string_buffer(1024)
        bytes_ret = wintypes.DWORD(0)

        success = kernel32.DeviceIoControl(
            self._handle,
            IOCTL_ATKACPI_METHOD,
            in_arr,
            len(in_buf),
            out_arr,
            1024,
            ctypes.byref(bytes_ret),
            None
        )
        if not success:
            err = ctypes.get_last_error()
            self._close_wmi()
            return False, 0, f"DeviceIoControl failed (err={err})"

        raw = out_arr.raw[:bytes_ret.value]
        ret_val = struct.unpack_from("<I", raw, 0)[0] if len(raw) >= 4 else 0
        return True, ret_val, f"0x{ret_val:X}"

    def _ensure_hid_dll(self):
        if self._hid_dll is None and IS_WINDOWS:
            hid = ctypes.WinDLL("hid")
            hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
            hid.HidD_SetFeature.restype = wintypes.BOOLEAN
            self._hid_dll = hid
        return self._hid_dll

    def _open_hid_endpoints(self) -> tuple[bool, str]:
        if not IS_WINDOWS or kernel32 is None:
            return False, "Non-Windows platform"
        if self._hid_endpoints:
            pids = sorted({f"0x{ep['pid']:04X}" for ep in self._hid_endpoints})
            return True, f"HID {','.join(pids)}"

        found = _enumerate_asus_aura_hid_devices()
        if not found:
            return False, "No ASUS Aura HID (0x0B05) endpoints found"

        opened = []
        for info in found:
            h = kernel32.CreateFileW(
                info["path"],
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None
            )
            if h and h != INVALID_HANDLE_VALUE:
                ep = dict(info)
                ep["handle"] = h
                opened.append(ep)

        if not opened:
            return False, "ASUS Aura HID found but open denied (Run as Admin)"

        self._hid_endpoints = opened
        self._hid_initialized = False
        pids = sorted({f"0x{ep['pid']:04X}" for ep in opened})
        return True, f"HID {','.join(pids)} ({len(opened)} ep)"

    def _write_hid_report(self, ep: dict, hid_dll, report_bytes: bytes) -> bool:
        h = ep["handle"]
        flen = max(len(report_bytes), int(ep.get("feat_len", 64)))
        buf = ctypes.create_string_buffer(report_bytes.ljust(flen, b"\x00"), flen)
        if bool(hid_dll.HidD_SetFeature(h, buf, flen)):
            return True
        olen = max(len(report_bytes), int(ep.get("out_len", 64)))
        obuf = ctypes.create_string_buffer(report_bytes.ljust(olen, b"\x00"), olen)
        written = wintypes.DWORD(0)
        return bool(kernel32.WriteFile(h, obuf, olen, ctypes.byref(written), None))

    def _wake_aura_hid_endpoints(self, hid_dll, report_id: int = 0x5D):
        """
        Releases Windows 11 Dynamic Lighting / LampArray (0x46 0x01), enables Aura autonomous
        mode (0x5D 0xBD 0x01), and sends the official ASUS Tech.Inc. HID init signature.
        """
        if self._hid_initialized:
            return
        self._hid_initialized = True
        init_sig = bytes([report_id]) + b"ASUS Tech.Inc."
        for ep in self._hid_endpoints:
            try:
                # 1. Release Windows Dynamic Lighting (LampArray -> EC/Aura mode)
                self._write_hid_report(ep, hid_dll, bytes([0x46, 0x01]))
                # 2. Switch controller to direct Aura autonomous control
                self._write_hid_report(ep, hid_dll, bytes([report_id, 0xBD, 0x01]))
                # 3. Official ASUS Aura HID handshake
                self._write_hid_report(ep, hid_dll, init_sig)
                # 4. Enable keyboard lighting zone
                self._write_hid_report(ep, hid_dll, bytes([report_id, 0xBD, 0x01, 0xAE, 0x05, 0x22, 0xFF, 0xFF]))
            except Exception:
                pass

    def _send_aura_hid_color(
        self,
        r: int,
        g: int,
        b: int,
        mode_id: int,
        report_id: int = 0x5D,
        apply_cmd: int = 0xB5,
    ) -> tuple[bool, str]:
        ok, tag = self._open_hid_endpoints()
        if not ok:
            return False, tag

        try:
            hid = self._ensure_hid_dll()
            self._wake_aura_hid_endpoints(hid, report_id=report_id)

            color_pkt = encode_aura_hid_color_packet(r, g, b, mode_id, report_id=report_id)
            apply_pkt = bytes([report_id & 0xFF, apply_cmd & 0xFF])
            any_ok = False
            ok_pids = []

            for ep in self._hid_endpoints:
                # Skip pure LampArray-only endpoint for Aura 0x5D color frames unless it's the only one
                if ep["usage_page"] == ASUS_LAMPARRAY_USAGE_PAGE and len(self._hid_endpoints) > 1:
                    continue
                if self._write_hid_report(ep, hid, color_pkt):
                    self._write_hid_report(ep, hid, apply_pkt)
                    any_ok = True
                    ok_pids.append(f"0x{ep['pid']:04X}")

            if not any_ok:
                self._close_hid()
                return False, f"Aura HID write failed (0x{report_id:02X}/0x{apply_cmd:02X})"

            return True, f"HID {','.join(sorted(set(ok_pids)))} (0x{report_id:02X}/0x{apply_cmd:02X})"
        except Exception as e:
            self._close_hid()
            return False, f"HID error: {str(e)[:45]}"

    def _send_wmi_color(self, dev_id: int, r: int, g: int, b: int, mode_id: int, cmd_byte: int) -> tuple[bool, str]:
        payload = encode_wmi_rgb_payload(dev_id, r, g, b, mode_id, cmd_byte=cmd_byte)
        ok, _, ret_str = self._send_raw_devs(payload)
        return ok, ret_str

    def get_system_diagnostics(self) -> dict:
        """Collects complete model, ACPI WMI, Aura HID, and conflict diagnostics for the Setup Wizard."""
        with self._lock:
            self._model_info = get_laptop_model_info()
            wmi_ok, wmi_msg = self._open_wmi_device()
            p56, v56 = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE) if wmi_ok else (False, 0)
            p5a, v5a = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE2) if wmi_ok else (False, 0)
            hid_devs = _enumerate_asus_aura_hid_devices()
            dyn_light = is_windows_dynamic_lighting_enabled()
            conflicts = detect_conflicting_rgb_apps()
            try:
                is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin()) if IS_WINDOWS else False
            except Exception:
                is_admin = False

            return {
                "manufacturer": self._model_info["manufacturer"],
                "model": self._model_info["model"],
                "bios": self._model_info["bios"],
                "os": self._model_info["os"],
                "is_admin": is_admin,
                "wmi_ok": wmi_ok,
                "wmi_path": self._dev_path or "None",
                "wmi_msg": wmi_msg,
                "wmi_gen1_present": p56,
                "wmi_gen1_dsts": f"0x{v56:08X}",
                "wmi_gen2_present": p5a,
                "wmi_gen2_dsts": f"0x{v5a:08X}",
                "hid_devices": [
                    {
                        "pid": f"0x{d['pid']:04X}",
                        "usage_page": f"0x{d['usage_page']:04X}",
                        "feat_len": d["feat_len"],
                        "out_len": d["out_len"],
                    }
                    for d in hid_devs
                ],
                "dynamic_lighting_on": dyn_light,
                "conflicting_apps": conflicts,
            }

    def get_calibration_candidates(self, diag: dict | None = None) -> list[str]:
        """
        Returns a smart, model-prioritized list of protocols to test during Setup Calibration.
        Eliminates guesswork across 2019-2026 ASUS TUF models.
        """
        if diag is None:
            diag = self.get_system_diagnostics()

        model_u = (diag.get("model") or "").upper()
        wmi_ok = bool(diag.get("wmi_ok"))
        p56 = bool(diag.get("wmi_gen1_present"))
        p5a = bool(diag.get("wmi_gen2_present"))
        has_hid = len(diag.get("hid_devices") or []) > 0

        # Identify newer 2024-2026 Aura HID / Gen 2 chassis codes
        is_modern_hid_chassis = any(
            code in model_u for code in ("FA608", "FX608", "FA607", "FX607", "FA401", "FX401", "FA808", "GA", "GU", "G614", "G634")
        )
        is_commit_prone_gen1 = any(
            code in model_u for code in ("FA507", "FX507", "FA707", "FX707", "FA506", "FX506", "FA706")
        )

        ordered: list[str] = []

        def _add(proto: str):
            if proto not in ordered:
                ordered.append(proto)

        if is_modern_hid_chassis and has_hid:
            _add(PACKET_FORMATS[6])  # Aura HID 0x5D Live Apply (0xB5)
            _add(PACKET_FORMATS[7])  # Aura HID 0x5D Commit (0xB4)
            if p5a or wmi_ok:
                _add(PACKET_FORMATS[4])  # WMI Gen 2 Live RAM
                _add(PACKET_FORMATS[5])  # WMI Gen 2 Direct Commit
            if p56 or wmi_ok:
                _add(PACKET_FORMATS[1])
                _add(PACKET_FORMATS[2])
        else:
            if p56:
                if is_commit_prone_gen1:
                    _add(PACKET_FORMATS[2])  # WMI Gen 1 Direct Commit (0xB3)
                    _add(PACKET_FORMATS[1])  # WMI Gen 1 Live RAM (0xB4)
                    _add(PACKET_FORMATS[3])  # WMI Gen 1 Dual (0xB3+0xB4)
                else:
                    _add(PACKET_FORMATS[1])  # WMI Gen 1 Live RAM (0xB4) — FX706HF default
                    _add(PACKET_FORMATS[2])  # WMI Gen 1 Direct Commit (0xB3)
                    _add(PACKET_FORMATS[3])  # WMI Gen 1 Dual (0xB3+0xB4)
            if p5a:
                _add(PACKET_FORMATS[4])  # WMI Gen 2 Live RAM (0xB4)
                _add(PACKET_FORMATS[5])  # WMI Gen 2 Direct Commit (0xB3)
            if has_hid:
                _add(PACKET_FORMATS[6])  # Aura HID 0x5D Live Apply
                _add(PACKET_FORMATS[7])  # Aura HID 0x5D Commit
                _add(PACKET_FORMATS[8])  # Aura HID Legacy 0x5A

        # If WMI handle opened even though DSTS didn't flag bit 16, still offer WMI candidates
        if wmi_ok:
            for p in (PACKET_FORMATS[1], PACKET_FORMATS[2], PACKET_FORMATS[3], PACKET_FORMATS[4], PACKET_FORMATS[5]):
                _add(p)
        if has_hid:
            for p in (PACKET_FORMATS[6], PACKET_FORMATS[7], PACKET_FORMATS[8]):
                _add(p)

        # Always append Universal Broadcast as final catch-all
        _add(PACKET_FORMATS[9])
        return ordered

    def detect_hardware(self) -> str:
        """Probes available WMI & HID interfaces and returns a concise detected-hardware status string."""
        diag = self.get_system_diagnostics()
        with self._lock:
            self._auto_protocol = None
            candidates = self.get_calibration_candidates(diag)
            self._auto_protocol = candidates[0] if candidates else PACKET_FORMATS[1]
            model_short = diag.get("model", "ASUS TUF")
            if diag["wmi_gen1_present"] and diag["hid_devices"]:
                self._detected_label = f"{model_short} · WMI Gen 1 + Aura HID"
            elif diag["wmi_gen2_present"] and diag["hid_devices"]:
                self._detected_label = f"{model_short} · WMI Gen 2 + Aura HID"
            elif diag["wmi_gen1_present"]:
                self._detected_label = f"{model_short} · TUF WMI Gen 1 (0x00100056)"
            elif diag["wmi_gen2_present"]:
                self._detected_label = f"{model_short} · TUF WMI Gen 2 (0x0010005A)"
            elif diag["hid_devices"]:
                pids = ",".join(sorted({d["pid"] for d in diag["hid_devices"]}))
                self._detected_label = f"{model_short} · ASUS Aura HID ({pids})"
            elif diag["wmi_ok"]:
                self._detected_label = f"{model_short} · ACPI Connected ({diag['wmi_path']})"
            else:
                self._detected_label = "No ASUS ACPI/HID Interface Found (Run as Admin)"
            return self._detected_label

    def _resolve_auto_protocol(self) -> str:
        if self._auto_protocol is not None:
            return self._auto_protocol
        # Unlock-safe internal probe
        wmi_ok, _ = self._open_wmi_device()
        p56, _ = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE) if wmi_ok else (False, 0)
        p5a, _ = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE2) if wmi_ok else (False, 0)
        hid_devs = _enumerate_asus_aura_hid_devices()
        model_u = (self._model_info.get("model") or "").upper()
        is_modern_hid = any(c in model_u for c in ("FA608", "FX608", "FA607", "FX607", "FA401", "FX401"))
        if is_modern_hid and hid_devs:
            self._auto_protocol = PACKET_FORMATS[6]
        elif p56:
            self._auto_protocol = PACKET_FORMATS[1]
        elif p5a:
            self._auto_protocol = PACKET_FORMATS[4]
        elif hid_devs:
            self._auto_protocol = PACKET_FORMATS[6]
        else:
            self._auto_protocol = PACKET_FORMATS[1]
        return self._auto_protocol

    def _dispatch_protocol(self, proto: str, r: int, g: int, b: int, mode_id: int, hex_upper: str) -> tuple[bool, str]:
        if proto == PACKET_FORMATS[1]:  # WMI Gen 1 Live RAM (0xB4)
            ok, ret = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB4)
            return (ok, f"Synced {hex_upper} [Gen1 0xB4] ({ret})" if ok else ret)

        if proto == PACKET_FORMATS[2]:  # WMI Gen 1 Direct Commit (0xB3)
            ok, ret = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB3)
            return (ok, f"Synced {hex_upper} [Gen1 0xB3] ({ret})" if ok else ret)

        if proto == PACKET_FORMATS[3]:  # WMI Gen 1 Dual Set+Apply (0xB3+0xB4)
            ok1, ret1 = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB3)
            ok2, ret2 = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB4)
            ok = ok1 or ok2
            return (ok, f"Synced {hex_upper} [Gen1 0xB3+B4] ({ret1}/{ret2})" if ok else ret1)

        if proto == PACKET_FORMATS[4]:  # WMI Gen 2 Live RAM (0xB4)
            ok, ret = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE2, r, g, b, mode_id, 0xB4)
            return (ok, f"Synced {hex_upper} [Gen2 0xB4] ({ret})" if ok else ret)

        if proto == PACKET_FORMATS[5]:  # WMI Gen 2 Direct Commit (0xB3)
            ok, ret = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE2, r, g, b, mode_id, 0xB3)
            return (ok, f"Synced {hex_upper} [Gen2 0xB3] ({ret})" if ok else ret)

        if proto == PACKET_FORMATS[6]:  # Aura HID 0x5D Live Apply (0xB5)
            ok, tag = self._send_aura_hid_color(r, g, b, mode_id, report_id=0x5D, apply_cmd=0xB5)
            return (ok, f"Synced {hex_upper} via {tag}" if ok else tag)

        if proto == PACKET_FORMATS[7]:  # Aura HID 0x5D Commit (0xB4)
            ok, tag = self._send_aura_hid_color(r, g, b, mode_id, report_id=0x5D, apply_cmd=0xB4)
            return (ok, f"Synced {hex_upper} via {tag}" if ok else tag)

        if proto == PACKET_FORMATS[8]:  # Aura HID Legacy 0x5A
            ok, tag = self._send_aura_hid_color(r, g, b, mode_id, report_id=0x5A, apply_cmd=0xB5)
            return (ok, f"Synced {hex_upper} via {tag}" if ok else tag)

        if proto == PACKET_FORMATS[9]:  # Universal Broadcast (All Active WMI + HID)
            hits = []
            ok1, _ = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB3)
            ok2, _ = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB4)
            if ok1 or ok2:
                hits.append("WMI-G1")
            ok3, _ = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE2, r, g, b, mode_id, 0xB3)
            ok4, _ = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE2, r, g, b, mode_id, 0xB4)
            if ok3 or ok4:
                hits.append("WMI-G2")
            ok5, _ = self._send_aura_hid_color(r, g, b, mode_id, report_id=0x5D, apply_cmd=0xB5)
            if ok5:
                hits.append("AuraHID")
            if hits:
                return True, f"Broadcast {hex_upper} ({'+'.join(hits)})"
            return False, "No active WMI or Aura HID controller responded"

        # Default fallback
        ok, ret = self._send_wmi_color(ASUS_WMI_DEVID_TUF_RGB_MODE, r, g, b, mode_id, 0xB4)
        return (ok, f"Synced {hex_upper} [Gen1 0xB4] ({ret})" if ok else ret)

    def set_color(
        self,
        hex_color: str,
        mode_name: str = "Static",
        fmt: str = PACKET_FORMATS[0],
        swap_rg: bool = False,
    ) -> tuple[bool, str]:
        with self._lock:
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            if swap_rg:
                r, g = g, r
            mode_id = MODE_MAP.get(mode_name, 0)
            hex_upper = f"#{h.upper()}"
            norm_fmt = normalize_packet_format(fmt)

            if norm_fmt == PACKET_FORMATS[0]:
                proto = self._resolve_auto_protocol()
                ok, msg = self._dispatch_protocol(proto, r, g, b, mode_id, hex_upper)
                if ok:
                    return True, msg
                # Automatic cross-protocol fallback chain
                for fallback_proto in (PACKET_FORMATS[1], PACKET_FORMATS[2], PACKET_FORMATS[4], PACKET_FORMATS[6]):
                    if fallback_proto == proto:
                        continue
                    ok_f, msg_f = self._dispatch_protocol(fallback_proto, r, g, b, mode_id, hex_upper)
                    if ok_f:
                        self._auto_protocol = fallback_proto
                        return True, msg_f
                return False, msg

            return self._dispatch_protocol(norm_fmt, r, g, b, mode_id, hex_upper)

    def _close_wmi(self):
        if self._handle and self._handle != INVALID_HANDLE_VALUE and kernel32 is not None:
            try:
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
        self._handle = None
        self._dev_path = None

    def _close_hid(self):
        if kernel32 is not None:
            for ep in self._hid_endpoints:
                h = ep.get("handle")
                if h and h != INVALID_HANDLE_VALUE:
                    try:
                        kernel32.CloseHandle(h)
                    except Exception:
                        pass
        self._hid_endpoints = []
        self._hid_initialized = False

    def close(self):
        self._close_wmi()
        self._close_hid()
