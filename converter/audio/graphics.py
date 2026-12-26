"""Which graphics cards of this computer can do the listening. No window code in here."""

import ctypes
import os
import struct
import sys
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Card:
    """kind is what it is used with: cuda or vulkan. place is its place in the list of that."""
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


# What is in the program for CUDA that the app downloads: ready-made code for the 30 and 40 series, and for the others code
# that the driver has to translate, which only one as new as CUDA 12.4 can. (version of CUDA, that of the driver)
_OLDEST_CARD, _READY_MADE = (5, 0), ((8, 6), (8, 9))
_DRIVER, _NEWER_DRIVER = (12000, "528.33"), (12040, "551.61")


@lru_cache(1)
def nvidia_cards():
    """[(name, its generation as two numbers, the newest CUDA that the driver knows)] of the NVIDIA cards, the best first."""
    found = []
    try:
        library = ctypes.WinDLL("nvcuda.dll") if sys.platform == "win32" else ctypes.CDLL("libcuda.so.1")
        version, count, device = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        if (library.cuInit(0) or library.cuDriverGetVersion(ctypes.byref(version))
                or library.cuDeviceGetCount(ctypes.byref(count))):
            return []
        for place in range(count.value):
            name, first, second = ctypes.create_string_buffer(200), ctypes.c_int(), ctypes.c_int()
            if (library.cuDeviceGet(ctypes.byref(device), place) or library.cuDeviceGetName(name, len(name), device)
                    or library.cuDeviceGetAttribute(ctypes.byref(first), 75, device)
                    or library.cuDeviceGetAttribute(ctypes.byref(second), 76, device)):
                break           # the places of the others have to stay right
            found.append((name.value.decode("utf-8", "replace"), (first.value, second.value), version.value))
    except (OSError, AttributeError):
        return []
    return found


def cuda_problem():
    """Why CUDA cannot work here, as far as the driver knows, or an empty text."""
    if not has_nvidia():
        return "There is no NVIDIA card here, or its driver is missing."
    if sys.platform != "win32":
        return ""           # the user made or chose that program
    if not (found := nvidia_cards()):
        return "The driver of the NVIDIA card does not offer CUDA."
    problems = [_too_old(*card) for card in found]
    return "" if "" in problems else problems[0]


def _too_old(name, generation, version):
    """Why CUDA cannot work with this NVIDIA card, or an empty text."""
    if generation < _OLDEST_CARD:
        return f"The {name} is too old for it."
    needed, called = _DRIVER if generation in _READY_MADE else _NEWER_DRIVER
    return f"It needs a newer NVIDIA driver, at least {called}." if version < needed else ""


@lru_cache(8)
def power(card):
    """How many million million sums an NVIDIA card can do in a second, or 0 if nobody knows. It is the clock times the
    number of units, which do 128 times two of them at once in every card that CUDA can still work with."""
    try:
        library = ctypes.WinDLL("nvcuda.dll") if sys.platform == "win32" else ctypes.CDLL("libcuda.so.1")
        names = [name for name, _, _ in nvidia_cards()]
        plain = card.name.partition(" #")[0]
        place = card.place if card.kind == "cuda" else names.index(plain) if plain in names else -1
        device, clock, units = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        if (place < 0 or library.cuDeviceGet(ctypes.byref(device), place)
                or library.cuDeviceGetAttribute(ctypes.byref(clock), 13, device)
                or library.cuDeviceGetAttribute(ctypes.byref(units), 16, device)):
            return 0
        return clock.value * units.value * 256 / 1e9
    except (OSError, AttributeError):
        return 0


def vulkan_problem():
    return "" if vulkan_cards() else "No graphics card here has a driver with Vulkan 1.2 and what else it needs."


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
    return _with_devices(lambda library, devices: _sorted(
        [_facts(library, device) if _has_small_numbers(library, device) else (0, 0, "") for device in devices]), [])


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


def _has_small_numbers(library, device):
    """Whether the card can keep numbers of 16 bits, which the program for Vulkan needs."""
    small = (ctypes.c_uint64 * 8)(1000083000)               # VkPhysicalDevice16BitStorageFeatures
    every = (ctypes.c_uint64 * 64)(1000059000, ctypes.addressof(small))     # VkPhysicalDeviceFeatures2, 240 bytes
    try:
        library.vkGetPhysicalDeviceFeatures2(ctypes.c_void_p(device), every)
    except AttributeError:          # a version of Vulkan from before that
        return False
    return bool(struct.unpack_from("=I", bytes(small), 16)[0])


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


def cuda_cards():
    """The NVIDIA cards that CUDA can work with, the best first."""
    if cuda_problem():
        return []
    # On Linux, the user chose the program, so nobody knows here what it needs.
    found = [Card("cuda", card[0], place) for place, card in enumerate(nvidia_cards())
             if sys.platform != "win32" or not _too_old(*card)]
    return found or [CUDA]


def cards():
    """All ways to use a graphics card, the best first. Two that are the same get a number."""
    found = []
    for card in cuda_cards() + vulkan_cards():
        same = sum((other.kind, other.name.partition(" #")[0]) == (card.kind, card.name) for other in found)
        found.append(replace(card, name=f"{card.name} #{same + 1}") if same else card)
    return found
