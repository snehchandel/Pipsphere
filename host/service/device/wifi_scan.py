"""Nearby Wi-Fi networks, seen by this PC's own Wi-Fi adapter, so the user can pick PIP's network instead of typing it.

PIP scans only on its setup page; the PC sits next to PIP and sees the same networks. On Windows this reads the
Native Wi-Fi API (wlanapi.dll) through ctypes: SSIDs come back as their exact bytes (an iPhone's curly apostrophe
included, which is the usual reason a typed hotspot name never matches) and each access point's centre frequency
tells 2.4 GHz (the only band PIP's radio uses) from 5/6 GHz. No other system is supported yet: `scan()` then
reports `available: False` and the app keeps the typed name.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

SCAN_WAIT_S = 3.5  # a WlanScan takes 2-4 s; the BSS list is read after it
PRIVACY = 0x0010   # IEEE 802.11 capability bit: the network is encrypted
_lock = threading.Lock()


def band_of(freq_khz: int) -> str:
    mhz = freq_khz // 1000
    if 2400 <= mhz < 2500:
        return "2.4"
    if 5925 <= mhz <= 7125:
        return "6"
    if 4900 <= mhz < 5925:
        return "5"
    return ""


def decode_ssid(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def merge(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Access points -> one row per network name: best signal, every band seen, secured if any AP is.
    Hidden networks (empty names) are left out; PIP-capable (2.4 GHz) networks first, then by signal."""
    by: dict[str, dict[str, Any]] = {}
    for e in entries:
        ssid = e.get("ssid") or ""
        if not ssid.strip("\0 "):
            continue
        row = by.setdefault(ssid, {"ssid": ssid, "signal": 0, "bands": set(), "secured": False})
        row["signal"] = max(row["signal"], int(e.get("signal") or 0))
        if e.get("band"):
            row["bands"].add(e["band"])
        row["secured"] = row["secured"] or bool(e.get("secured"))
    out = []
    for row in by.values():
        bands = sorted(row["bands"], key=float)
        out.append({**row, "bands": bands, "pip_ok": "2.4" in bands or not bands})
    out.sort(key=lambda r: (not r["pip_ok"], -r["signal"], r["ssid"].lower()))
    return out


# ---- Windows Native Wi-Fi API ----------------------------------------------------------------------------------------
class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class WLAN_INTERFACE_INFO(ctypes.Structure):
    _fields_ = [("InterfaceGuid", GUID), ("strInterfaceDescription", ctypes.c_wchar * 256), ("isState", wintypes.DWORD)]


class WLAN_INTERFACE_INFO_LIST(ctypes.Structure):
    _fields_ = [("dwNumberOfItems", wintypes.DWORD), ("dwIndex", wintypes.DWORD),
                ("InterfaceInfo", WLAN_INTERFACE_INFO * 1)]


class DOT11_SSID(ctypes.Structure):
    _fields_ = [("uSSIDLength", wintypes.ULONG), ("ucSSID", ctypes.c_ubyte * 32)]


class WLAN_RATE_SET(ctypes.Structure):
    _fields_ = [("uRateSetLength", wintypes.ULONG), ("usRateSet", wintypes.USHORT * 126)]


class WLAN_BSS_ENTRY(ctypes.Structure):
    _fields_ = [("dot11Ssid", DOT11_SSID), ("uPhyId", wintypes.ULONG), ("dot11Bssid", ctypes.c_ubyte * 6),
                ("dot11BssType", ctypes.c_int), ("dot11BssPhyType", ctypes.c_int), ("lRssi", wintypes.LONG),
                ("uLinkQuality", wintypes.ULONG), ("bInRegDomain", ctypes.c_ubyte), ("usBeaconPeriod", wintypes.USHORT),
                ("ullTimestamp", ctypes.c_ulonglong), ("ullHostTimestamp", ctypes.c_ulonglong),
                ("usCapabilityInformation", wintypes.USHORT), ("ulChCenterFrequency", wintypes.ULONG),
                ("wlanRateSet", WLAN_RATE_SET), ("ulIeOffset", wintypes.ULONG), ("ulIeSize", wintypes.ULONG)]


class WLAN_BSS_LIST(ctypes.Structure):
    _fields_ = [("dwTotalSize", wintypes.DWORD), ("dwNumberOfItems", wintypes.DWORD),
                ("wlanBssEntries", WLAN_BSS_ENTRY * 1)]


def _windows_entries(rescan: bool) -> list[dict[str, Any]]:
    wlan = ctypes.WinDLL("wlanapi.dll")
    handle, version = wintypes.HANDLE(), wintypes.DWORD()
    err = wlan.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(handle))
    if err:
        raise OSError(f"this computer's Wi-Fi service did not answer (error {err})")
    entries: list[dict[str, Any]] = []
    try:
        ifaces = ctypes.POINTER(WLAN_INTERFACE_INFO_LIST)()
        if wlan.WlanEnumInterfaces(handle, None, ctypes.byref(ifaces)):
            raise OSError("could not list this computer's Wi-Fi adapters")
        try:
            n = ifaces.contents.dwNumberOfItems
            guids = []
            if n:
                arr = ctypes.cast(ctypes.byref(ifaces.contents.InterfaceInfo),
                                  ctypes.POINTER(WLAN_INTERFACE_INFO * n)).contents
                guids = [GUID.from_buffer_copy(i.InterfaceGuid) for i in arr]
        finally:
            wlan.WlanFreeMemory(ifaces)
        if not guids:
            raise OSError("this computer has no Wi-Fi adapter")
        if rescan:
            for g in guids:
                wlan.WlanScan(handle, ctypes.byref(g), None, None, None)
            time.sleep(SCAN_WAIT_S)
        for g in guids:
            bss = ctypes.POINTER(WLAN_BSS_LIST)()
            if wlan.WlanGetNetworkBssList(handle, ctypes.byref(g), None, 3, False, None, ctypes.byref(bss)):
                continue
            try:
                count = bss.contents.dwNumberOfItems
                if not count:
                    continue
                items = ctypes.cast(ctypes.byref(bss.contents.wlanBssEntries),
                                    ctypes.POINTER(WLAN_BSS_ENTRY * count)).contents
                for e in items:
                    raw = bytes(e.dot11Ssid.ucSSID[:min(32, e.dot11Ssid.uSSIDLength)])
                    entries.append({"ssid": decode_ssid(raw), "signal": int(e.uLinkQuality),
                                    "band": band_of(int(e.ulChCenterFrequency)),
                                    "secured": bool(e.usCapabilityInformation & PRIVACY)})
            finally:
                wlan.WlanFreeMemory(bss)
    finally:
        wlan.WlanCloseHandle(handle, None)
    return entries


def scan(rescan: bool = True) -> dict[str, Any]:
    """{available, networks: [{ssid, signal 0-100, bands ["2.4","5"], secured, pip_ok}], error}."""
    if sys.platform != "win32":
        return {"available": False, "networks": [], "error": "Looking for nearby networks works on Windows only for now."}
    with _lock:  # one scan at a time
        try:
            return {"available": True, "networks": merge(_windows_entries(rescan)), "error": ""}
        except OSError as e:
            return {"available": False, "networks": [], "error": str(e)}
