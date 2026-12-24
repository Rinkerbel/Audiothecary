"""Which graphics cards of this computer can do the listening. No window code in here."""

import ctypes
import os
import struct
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Card:
    """kind is what it is used with: cuda or vulkan. place is its place in the list of Vulkan."""
    kind: str
    name: str
    place: int = 0
    built_in: bool = False      # a part of the processor, which is often not quicker


CUDA = Card("cuda", "NVIDIA graphics card")
_NEEDED = 1 << 22 | 2 << 12     # Vulkan 1.2
_BUILT_IN, _SEPARATE, _VIRTUAL = 1, 2, 3        # what else there is, is the processor itself


def has_nvidia():
    """Whether this computer has the driver of an NVIDIA card, which the program for it needs."""
    if sys.platform == "win32":
        return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvcuda.dll").exists()
    return Path("/proc/driver/nvidia/version").exists()


class _About(ctypes.Structure):     # VkApplicationInfo
    _fields_ = [("kind", ctypes.c_int), ("next", ctypes.c_void_p), ("app", ctypes.c_char_p), ("version", ctypes.c_uint32),
                ("engine", ctypes.c_char_p), ("engine_version", ctypes.c_uint32), ("api", ctypes.c_uint32)]


class _Wanted(ctypes.Structure):    # VkInstanceCreateInfo
    _fields_ = [("kind", ctypes.c_int), ("next", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("about", ctypes.POINTER(_About)), ("layers", ctypes.c_uint32), ("layer_names", ctypes.c_void_p),
                ("extensions", ctypes.c_uint32), ("extension_names", ctypes.c_void_p)]


def _library():
    """Vulkan itself, which comes with the driver of a graphics card. OSError if it is not there."""
    return ctypes.WinDLL("vulkan-1.dll") if sys.platform == "win32" else ctypes.CDLL("libvulkan.so.1")


@lru_cache(1)
def vulkan_cards():
    """The cards whose driver has a new enough Vulkan, the separate ones first."""
    return _with_devices(lambda library, devices: _sorted([_facts(library, device) for device in devices]), [])


def _with_devices(use, usual):
    """What use(library, devices) gives, or usual without Vulkan."""
    try:
        library = _library()
        about = _About(kind=0, api=_NEEDED)
        wanted, instance = _Wanted(kind=1, about=ctypes.pointer(about)), ctypes.c_void_p()
        if library.vkCreateInstance(ctypes.byref(wanted), None, ctypes.byref(instance)):
            return usual
    except (OSError, AttributeError):
        return usual
    try:
        count = ctypes.c_uint32()
        library.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), None)
        devices = (ctypes.c_void_p * count.value)()
        if not count.value or library.vkEnumeratePhysicalDevices(instance, ctypes.byref(count), devices):
            return usual
        return use(library, devices[:count.value])
    finally:
        library.vkDestroyInstance(instance, None)


@lru_cache(8)
def vulkan_memory(place):
    """Bytes of the memory of a card itself, or 0."""
    def use(library, devices):
        if place >= len(devices):
            return 0
        room = (ctypes.c_uint64 * 128)()        # VkPhysicalDeviceMemoryProperties needs 520 bytes
        library.vkGetPhysicalDeviceMemoryProperties(ctypes.c_void_p(devices[place]), room)
        data = bytes(room)
        heaps = [struct.unpack_from("=QI", data, 264 + 16 * n) for n in range(min(16, struct.unpack_from("=I", data, 260)[0]))]
        return max((size for size, flags in heaps if flags & 1), default=0)
    return _with_devices(use, 0)


def _facts(library, device):
    """The first part of VkPhysicalDeviceProperties: (version of Vulkan, kind, name)."""
    room = (ctypes.c_uint64 * 256)()        # it needs 824 bytes
    library.vkGetPhysicalDeviceProperties(ctypes.c_void_p(device), room)
    api, _, _, _, kind, name = struct.unpack_from("=4Ii256s", bytes(room))
    return api, kind, name.split(b"\0")[0].decode("utf-8", "replace")


def _sorted(facts):
    cards = [Card("vulkan", name, place, kind == _BUILT_IN) for place, (api, kind, name) in enumerate(facts)
             if api >= _NEEDED and kind in (_BUILT_IN, _SEPARATE, _VIRTUAL)]
    return sorted(cards, key=lambda card: card.built_in)


def cards():
    """All ways to use a graphics card, the best first."""
    return [CUDA] * has_nvidia() + vulkan_cards()
