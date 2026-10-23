"""Fish API key in the current Windows user's credential vault."""
import ctypes
import os
from ctypes import wintypes

TARGET = "FairyTale/FishAudio"


class Credential(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


def vault():
    if os.name != "nt":
        raise ValueError("Fish API Key 저장은 Windows 자격 증명 관리자를 사용합니다.")
    dll = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
    dll.CredReadW.restype = wintypes.BOOL
    dll.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
    dll.CredWriteW.restype = wintypes.BOOL
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredDeleteW.restype = wintypes.BOOL
    dll.CredFree.argtypes = [ctypes.c_void_p]
    dll.CredFree.restype = None
    return dll


def read_key():
    dll = vault()
    pointer = ctypes.POINTER(Credential)()
    if not dll.CredReadW(TARGET, 1, 0, ctypes.byref(pointer)):
        if ctypes.get_last_error() == 1168:
            return None
        raise ValueError("Windows 자격 증명을 읽지 못했습니다.")
    try:
        return ctypes.string_at(pointer.contents.CredentialBlob, pointer.contents.CredentialBlobSize).decode("utf-8")
    finally:
        dll.CredFree(pointer)


def save_key(key):
    raw = key.encode("utf-8")
    blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    credential = Credential(Type=1, TargetName=TARGET, CredentialBlobSize=len(raw),
                            CredentialBlob=blob, Persist=2, UserName="FishAudio")
    if not vault().CredWriteW(ctypes.byref(credential), 0):
        raise ValueError("Windows 자격 증명을 저장하지 못했습니다.")


def delete_key():
    if not vault().CredDeleteW(TARGET, 1, 0) and ctypes.get_last_error() != 1168:
        raise ValueError("Windows 자격 증명을 삭제하지 못했습니다.")
