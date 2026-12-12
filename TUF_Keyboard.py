import ctypes
from ctypes import wintypes
import struct
import threading

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

IOCTL_ATKACPI_METHOD = 0x0022240C

# ASUS TUF / Gaming WMI Device IDs
# Verified on FX706HF: ONLY 0x00100056 or 0x0010005A is written; 0x00100057 is NEVER touched.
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
    "Auto-Detect (All TUF Models — Live RAM)",
    "WMI 0x00100056 (TUF Gen 1 / FX706HF — Live RAM)",
    "WMI 0x0010005A (TUF Gen 2 / 2024+ — Live RAM)",
    "ASUS Aura HID (I2C/USB 0x0B05 — TUF A16/F16/A14)",
    "WMI 0x00100056 (Save to EC: 0xB3)",
    "WMI 0x0010005A (Save to EC: 0xB3)",
]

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


def _find_asus_aura_hid_info() -> tuple[str | None, int, int, int]:
    """
    Scans Win32 HID interfaces for ASUS (VID 0x0B05) Aura Backlight (UsagePage 0xFF31)
    or known TUF/ROG keyboard backlight PIDs.
    Returns (device_path, product_id, feature_report_len, output_report_len).
    """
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
            return None, 0, 64, 64

        best_candidates: list[tuple[int, str, int, int, int]] = []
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
                if "vid_0b05" not in dev_path.lower():
                    continue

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
                                    if caps.UsagePage == ASUS_AURA_USAGE_PAGE:
                                        prio = 0 if attrs.ProductID in ASUS_TUF_HID_PIDS else 1
                                        best_candidates.append((prio, dev_path, attrs.ProductID, feat_len, out_len))
                                    elif attrs.ProductID in ASUS_TUF_HID_PIDS and caps.UsagePage >= 0xFF00:
                                        best_candidates.append((2, dev_path, attrs.ProductID, feat_len, out_len))
                            finally:
                                hid.HidD_FreePreparsedData(ppd)
                finally:
                    kernel32.CloseHandle(h)
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(dev_info)

        if best_candidates:
            best_candidates.sort(key=lambda item: item[0])
            _, p, pid, fl, ol = best_candidates[0]
            return p, pid, fl, ol
        return None, 0, 64, 64
    except Exception:
        return None, 0, 64, 64


class TUFKeyboardController:
    """
    Universal ASUS TUF Gaming RGB Keyboard Controller:
      1. WMI Gen 1 (0x00100056): FX505, FX705, FX506, FA506, FX706 (FX706HF), FA706, FX507, FA507, FX707, FA707, Dash F15.
      2. WMI Gen 2 (0x0010005A): 2024-2026 TUF Gaming A15/A17/F15/F17/A16/F16/A14 models.
      3. ASUS Aura HID (0x0B05 / 0xFF31): I2C-HID / USB-HID TUF & ROG models (A16 FA608, F16 FX608, A14 FA401, ITE5570/8910)
         with automatic Windows Dynamic Lighting / LampArray release handshake so hardware RGB responds immediately.
    Note: 0x00100057 is NEVER written.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._handle = None
        self._dev_path = None
        self._hid_handle = None
        self._hid_path = None
        self._hid_pid = 0
        self._hid_feat_len = 64
        self._hid_out_len = 64
        self._hid_initialized = False
        self._hid_dll = None
        self._auto_backend = None
        self._detected_label = "Auto-Detect Ready (All TUF Models)"

    def _open_wmi_device(self) -> tuple[bool, str]:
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

        return False, "No ACPI handle: " + ", ".join(errors)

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
        # Bit 16 (0x00010000) indicates device presence in ASUS ATKACPI DSTS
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
            self.close()
            return False, 0, f"DeviceIoControl failed (err={err})"

        raw = out_arr.raw[:bytes_ret.value]
        ret_val = struct.unpack_from("<I", raw, 0)[0] if len(raw) >= 4 else 0
        return True, ret_val, f"0x{ret_val:X}"

    def _open_hid_device(self) -> tuple[bool, str]:
        if self._hid_handle and self._hid_handle != INVALID_HANDLE_VALUE:
            return True, f"HID 0x{self._hid_pid:04X}"

        path, pid, feat_len, out_len = _find_asus_aura_hid_info()
        if not path:
            return False, "No ASUS Aura HID (0x0B05/0xFF31) device found"

        h = kernel32.CreateFileW(
            path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None
        )
        if not h or h == INVALID_HANDLE_VALUE:
            err = ctypes.get_last_error()
            return False, f"HID open failed (err={err})"

        self._hid_handle = h
        self._hid_path = path
        self._hid_pid = pid
        self._hid_feat_len = feat_len
        self._hid_out_len = out_len
        self._hid_initialized = False
        return True, f"HID 0x{pid:04X}"

    def _send_hid_packet(self, hid_dll, report_bytes: bytes) -> bool:
        flen = max(len(report_bytes), self._hid_feat_len)
        padded = report_bytes.ljust(flen, b"\x00")
        buf = ctypes.create_string_buffer(padded, flen)
        if bool(hid_dll.HidD_SetFeature(self._hid_handle, buf, flen)):
            return True
        olen = max(len(report_bytes), self._hid_out_len)
        opadded = report_bytes.ljust(olen, b"\x00")
        obuf = ctypes.create_string_buffer(opadded, olen)
        written = wintypes.DWORD(0)
        return bool(kernel32.WriteFile(self._hid_handle, obuf, olen, ctypes.byref(written), None))

    def _wake_aura_hid_controller(self, hid_dll):
        """
        Switches ITE5570 / Aura HID controllers out of Windows Dynamic Lighting (LampArray)
        into direct Aura hardware control mode so color packets take effect immediately.
        """
        if self._hid_initialized:
            return
        self._hid_initialized = True
        try:
            # Release Windows LampArray / enable autonomous Aura mode (0x46 0x01 & 0x5D 0xBD 0x01)
            self._send_hid_packet(hid_dll, bytes([0x46, 0x01]))
            self._send_hid_packet(hid_dll, bytes([0x5D, 0xBD, 0x01]))
        except Exception:
            pass

    def _send_aura_hid_color(self, r: int, g: int, b: int, mode_id: int) -> tuple[bool, str]:
        ok, msg = self._open_hid_device()
        if not ok:
            return False, msg

        try:
            if self._hid_dll is None:
                hid = ctypes.WinDLL("hid")
                hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
                hid.HidD_SetFeature.restype = wintypes.BOOLEAN
                self._hid_dll = hid
            hid = self._hid_dll

            self._wake_aura_hid_controller(hid)

            pkt = bytes([0x5D, 0xB3, 0x00, mode_id & 0xFF, r & 0xFF, g & 0xFF, b & 0xFF, 0xEB])
            sent = self._send_hid_packet(hid, pkt)
            if not sent:
                err = ctypes.get_last_error()
                self._close_hid()
                return False, f"HID RGB write failed (err={err})"

            # Latch / apply frame
            self._send_hid_packet(hid, bytes([0x5D, 0xB4]))
            return True, f"HID 0x{self._hid_pid:04X}"
        except Exception as e:
            self._close_hid()
            return False, f"HID error: {str(e)[:40]}"

    def detect_hardware(self) -> str:
        """Probes available WMI & HID interfaces and returns a clear hardware status string."""
        with self._lock:
            self._auto_backend = None
            backend = self._resolve_auto_backend()
            return self._detected_label

    def _resolve_auto_backend(self) -> str:
        if self._auto_backend is not None:
            return self._auto_backend

        wmi_ok, _ = self._open_wmi_device()
        if wmi_ok:
            p56, _ = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE)
            if p56:
                self._auto_backend = "wmi_56"
                self._detected_label = f"Detected: TUF WMI Gen 1 (0x00100056 via {self._dev_path})"
                return self._auto_backend
            p5a, _ = self._query_dsts(ASUS_WMI_DEVID_TUF_RGB_MODE2)
            if p5a:
                self._auto_backend = "wmi_5a"
                self._detected_label = f"Detected: TUF WMI Gen 2 (0x0010005A via {self._dev_path})"
                return self._auto_backend

        hid_path, hid_pid, _, _ = _find_asus_aura_hid_info()
        if hid_path:
            self._auto_backend = "hid"
            self._detected_label = f"Detected: ASUS Aura HID (0x0B05:0x{hid_pid:04X})"
            return self._auto_backend

        if wmi_ok:
            self._auto_backend = "wmi_56"
            self._detected_label = f"Connected: ACPI WMI Fallback ({self._dev_path})"
            return self._auto_backend

        self._auto_backend = "wmi_56"
        self._detected_label = "No ASUS ACPI/HID Interface Found (Run as Admin)"
        return self._auto_backend

    def _send_wmi_color(self, dev_id: int, r: int, g: int, b: int, mode_id: int, save_ec: bool) -> tuple[bool, str]:
        cmd_byte = 0xB3 if save_ec else 0xB4
        ctrl1 = cmd_byte | ((mode_id & 0xFF) << 8) | (r << 16) | (g << 24)
        ctrl2 = (b & 0xFF) | (0xEB << 8)
        payload = struct.pack("<III", dev_id, ctrl1, ctrl2)
        ok, _, ret_str = self._send_raw_devs(payload)
        return ok, ret_str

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
            is_auto = fmt.startswith("Auto-Detect")

            if is_auto:
                backend = self._resolve_auto_backend()
            elif "0x0010005A" in fmt:
                backend = "wmi_5a"
            elif "Aura HID" in fmt:
                backend = "hid"
            else:
                backend = "wmi_56"

            if backend == "hid":
                ok, tag = self._send_aura_hid_color(r, g, b, mode_id)
                if ok:
                    return True, f"Synced {hex_color.upper()} via {tag}"
                if not is_auto:
                    return False, tag
                # Auto-detect fallback to WMI if HID fails
                backend = "wmi_56"

            dev_id = ASUS_WMI_DEVID_TUF_RGB_MODE2 if backend == "wmi_5a" else ASUS_WMI_DEVID_TUF_RGB_MODE
            save_ec = ("0xB3" in fmt)
            ok, ret_str = self._send_wmi_color(dev_id, r, g, b, mode_id, save_ec)
            if not ok and is_auto:
                # Try alternate WMI DEVID before giving up
                alt_id = ASUS_WMI_DEVID_TUF_RGB_MODE if dev_id == ASUS_WMI_DEVID_TUF_RGB_MODE2 else ASUS_WMI_DEVID_TUF_RGB_MODE2
                ok_alt, ret_alt = self._send_wmi_color(alt_id, r, g, b, mode_id, save_ec)
                if ok_alt:
                    self._auto_backend = "wmi_5a" if alt_id == ASUS_WMI_DEVID_TUF_RGB_MODE2 else "wmi_56"
                    return True, f"Synced {hex_color.upper()} [0x{alt_id:08X}] ({ret_alt})"
                # Finally try Aura HID fallback
                ok_hid, tag_hid = self._send_aura_hid_color(r, g, b, mode_id)
                if ok_hid:
                    self._auto_backend = "hid"
                    return True, f"Synced {hex_color.upper()} via {tag_hid}"
                return False, ret_str
            if not ok:
                return False, ret_str
            return True, f"Synced {hex_color.upper()} [0x{dev_id:08X}] ({ret_str})"

    def _close_hid(self):
        if self._hid_handle and self._hid_handle != INVALID_HANDLE_VALUE:
            try:
                kernel32.CloseHandle(self._hid_handle)
            except Exception:
                pass
        self._hid_handle = None
        self._hid_path = None
        self._hid_initialized = False

    def close(self):
        if self._handle and self._handle != INVALID_HANDLE_VALUE:
            try:
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
        self._handle = None
        self._dev_path = None
        self._close_hid()
