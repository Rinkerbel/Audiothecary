#!/usr/bin/env python3
"""Measures how quick speech recognition is on this Linux computer. Audiothecary is a free app that prepares audiobooks, and
it finds the chapters by listening. This helps it to say beforehand how long that takes on all kinds of computers.

    python3 measure-speed.py

It downloads up to 1.3 GB into a folder of its own, and removes that at the end. Nothing is installed, no root is needed,
and nothing is sent. The result is a small file next to this one, with only the hardware and the speeds in it.
"Measure speed.bat" does the same on Windows. This works with Python 3.6, so that it runs on an old system.
"""

import ctypes
import glob
import hashlib
import json
import math
import os
import platform
import re
import shutil
import random
import subprocess
import sys
import tarfile
import time
import urllib.request
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "audiothecary-speed-test"
LIMIT = 30 * 60             # seconds, without the downloads
WHISPER = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-ubuntu-x64.tar.gz"
VULKAN = "https://github.com/ggml-org/llama.cpp/releases/download/b12359/llama-b12359-bin-ubuntu-vulkan-x64.tar.gz"
SPEECH = "https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.6/samples/jfk.wav"
OLDEST = (2, 34)            # of glibc, for those programs
# {name: (file, kind of its check, check, MB, how much work it is, what whisper.cpp calls it)}
NEEDS = {"tiny": 185, "base": 255, "small": 525, "parakeet": 700, "turbo": 1250}       # MB of memory
MODELS = {
    "tiny": ("ggml-tiny.en-q5_1.bin", "sha1", "3fb92ec865cbbc769f08137f22470d6b66e071b6", 31, 0.7, "tiny.en"),
    "base": ("ggml-base.en-q5_1.bin", "sha1", "d26d7ce5a1b6e57bea5d0431b9c20ae49423c94a", 57, 1, "base.en"),
    "small": ("ggml-small.en-q5_1.bin", "sha1", "20f54878d608f94e4a8ee3ae56016571d47cba34", 181, 3, "small.en"),
    "parakeet": ("ggml-parakeet-tdt-0.6b-v3-q4_k.bin", "sha256",
                 "8b205b8b39c6535e153de6fb11c51db46125d45c4f16ba496fe41a0fe71b885e", 396, 0.65, ""),
    "turbo": ("ggml-large-v3-turbo-q5_0.bin", "sha1", "e050f7970618a659205450ad97eb95a18d69c9ee", 547, 10.7, "large.v3.turbo")}
TOLD = re.compile(r"time =|system_info|ggml_vulkan: \d|using \w+ backend|using device|Device \d|backend from|ASSERT|"
                  r"error|failed|GLIBC|cannot open|Illegal", re.I)

FULL = re.compile(r"out ?of ?(device|host)? ?memory|failed to allocate|bad_alloc|unable to allocate|not enough memory", re.I)

began, paused = time.monotonic(), 0.0
steps_done, steps_planned = 0, 0
result = {"version": 1, "steps": [], "notes": []}
target = None


class Stop(Exception):
    """What the user has to know, and then it is over."""


def spent():
    return time.monotonic() - began - paused


def clean(text):
    """Without the folders of this computer, which can have a name in them."""
    return re.sub(r"(?<![\w:/])/[^\s'\"]*/", "", str(text).replace(str(WORK), "").replace(str(Path.home()), ""))


def note(text):
    text = clean(text)
    result["notes"].append(text)
    print("  " + text)


def save():
    global target
    text = json.dumps(result)
    try:
        target.write_text(text)
    except OSError:
        target = Path.home() / target.name
        target.write_text(text)


def read(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- what this computer is

def look():
    about = read("/proc/cpuinfo")
    name = re.search(r"model name\s*: (.*)", about)
    flags = (re.search(r"flags\s*: (.*)", about) or [0, ""])[1].split()
    places = {(read(folder + "/physical_package_id"), read(folder + "/core_id"))
              for folder in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology")}
    threads = len(os.sched_getaffinity(0))
    quickest = [int(value) // 1000 for value in map(read, sorted(glob.glob(
        "/sys/devices/system/cpu/cpu[0-9]*/cpufreq/cpuinfo_max_freq"))) if value.isdigit()]
    result["processor"] = {
        "name": name[1] if name else platform.machine(), "cores": len(places) or threads, "threads": threads,
        # Fast and slow cores have different ones.
        "mhz": max(quickest or [0]), "all_mhz": {str(mhz): quickest.count(mhz) for mhz in sorted(set(quickest))},
        "l2": read("/sys/devices/system/cpu/cpu0/cache/index2/size"), "l3": read("/sys/devices/system/cpu/cpu0/cache/index3/size"),
        "governor": read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
        **{flag: flag in flags for flag in ("sse4_2", "avx", "avx2", "fma", "f16c", "avx512f", "avx_vnni", "avx512_vnni")}}
    memory = re.search(r"MemTotal:\s+(\d+)", read("/proc/meminfo"))
    result["memory"] = {"gb": round(int(memory[1]) / (1 << 20), 1) if memory else 0}
    system = re.search(r'PRETTY_NAME="?([^"\n]*)', read("/etc/os-release"))
    result["system"] = system[1] if system else "Linux"
    result["kernel"], result["glibc"] = platform.release(), platform.libc_ver()[1]
    result["battery"] = "none"
    for supply in glob.glob("/sys/class/power_supply/*"):
        if read(supply + "/type") == "Battery" and read(supply + "/scope") != "Device":
            result["battery"] = "on battery" if read(supply + "/status") == "Discharging" else "plugged in"
    try:
        said = subprocess.run(["lspci"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10).stdout
        result["cards"] = [line.split(": ", 1)[-1] for line in said.splitlines() if re.search("VGA|3D|Display", line)]
    except (OSError, subprocess.SubprocessError):
        result["cards"] = []
    result["nvidia"] = nvidia()


def nvidia():
    """What the driver says about the NVIDIA cards: clock, units, memory clock, memory width and generation."""
    try:
        library = ctypes.CDLL("libcuda.so.1")
        version, count, device, value = (ctypes.c_int() for _ in range(4))
        if library.cuInit(0) or library.cuDriverGetVersion(ctypes.byref(version)) or library.cuDeviceGetCount(ctypes.byref(count)):
            return "no CUDA"
        found = "driver {}".format(version.value)
        for place in range(count.value):
            name = ctypes.create_string_buffer(200)
            library.cuDeviceGet(ctypes.byref(device), place)
            library.cuDeviceGetName(name, 200, device)
            found += "; " + name.value.decode("utf-8", "replace")
            for which in (13, 16, 36, 37, 75, 76):
                wrong = library.cuDeviceGetAttribute(ctypes.byref(value), which, device)
                found += " {}={}".format(which, -1 if wrong else value.value)
        return found
    except (OSError, AttributeError):
        return ""


# ---------------------------------------------------------------- downloads

def get(address, name, kind, check, size):
    """The file, or None if it did not work."""
    global paused
    file, start = WORK / name, time.monotonic()
    if file.exists():
        return file
    part, digest, got, shown = WORK / (name + ".part"), hashlib.new(kind), 0, 0
    try:
        request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=60) as answer, open(str(part), "wb") as out:
            for block in iter(lambda: answer.read(1 << 18), b""):
                out.write(block)
                digest.update(block)
                got += len(block)
                if time.monotonic() - shown > 0.5:
                    shown = time.monotonic()
                    print("\r  Downloading {}: {} %, {} of {} MB ".format(name, min(99, (got >> 20) * 100 // size), got >> 20, size),
                          end="", flush=True)
        print("\r  Downloaded {}, {} MB{}".format(name, size, " " * 20))
        if digest.hexdigest() != check:
            raise OSError("It is not the right file.")
        os.replace(str(part), str(file))
        return file
    except (OSError, ValueError) as error:
        print()
        note("{} could not be downloaded: {}".format(name, error))
        return None
    finally:
        paused += time.monotonic() - start


def model_file(model):
    name, kind, check, size = MODELS[model][:4]
    site = "ggml-org/parakeet-GGUF" if model == "parakeet" else "ggerganov/whisper.cpp"
    return get("https://huggingface.co/{}/resolve/main/{}".format(site, name), name, kind, check, size)


def unpack(file, folder, wanted=lambda name: True):
    """All files of a .tar.gz go straight into the folder."""
    folder.mkdir(exist_ok=True)
    with tarfile.open(str(file)) as packed:
        links = []
        for one in packed:
            name = os.path.basename(one.name)
            if not wanted(name):
                continue
            if one.isfile():
                with open(str(folder / name), "wb") as out:
                    shutil.copyfileobj(packed.extractfile(one), out)
                (folder / name).chmod(0o755)
            elif one.issym():
                links.append((folder / name, os.path.basename(one.linkname)))
        for link, place in links:
            if not link.exists():
                link.symlink_to(place)
    (folder / "ready").touch()


def pieces(sound):
    """The example that comes with whisper.cpp, cut in pieces of the usual lengths."""
    with wave.open(str(sound)) as source:
        speech = source.readframes(11 * 16000) * 4
    for number in range(12):
        for length in (8, 28):
            start = number * 8000 * 2
            with wave.open(str(WORK / "{}-{}.wav".format(length, number)), "wb") as out:
                out.setparams((1, 2, 16000, 0, "NONE", ""))
                out.writeframes(speech[start:start + round((length + 0.4) * 32000)])


# ---------------------------------------------------------------- one step

def number(pattern, text):
    found = re.search(pattern, text)
    return int(found[1]) if found else 0


def free_memory():
    """MB"""
    return number(r"MemAvailable:\s+(\d+)", read("/proc/meminfo")) >> 10


class Watch:
    """What the computer does while a step runs, to see whether memory or heat held it back."""

    def __init__(self):
        self.free, self.most, self.clocks, self.heat, self.card = [free_memory()], 0, [], 0, []
        self.swapped, self.card_said = number(r"pswpout (\d+)", read("/proc/vmstat")), -9

    def look(self, pid):
        self.free.append(free_memory())
        self.most = max(self.most, number(r"VmHWM:\s+(\d+)", read("/proc/{}/status".format(pid))) >> 10)
        clocks = sorted(float(one) for one in re.findall(r"cpu MHz\s*: ([\d.]+)", read("/proc/cpuinfo")))
        if clocks:
            busy = clocks[-result["processor"]["cores"]:]
            self.clocks.append(sum(busy) / len(busy))
        self.heat = max([self.heat, *(int(read(zone + "/temp") or 0) // 1000 for zone in glob.glob("/sys/class/thermal/thermal_zone*")
                                      if read(zone + "/type") in ("x86_pkg_temp", "k10temp", "acpitz")
                                      and read(zone + "/temp").lstrip("-").isdigit()),
                         *(int(read(one)) // 1000 for hw in glob.glob("/sys/class/hwmon/hwmon*") if read(hw + "/name") in ("k10temp", "coretemp")
                           for one in glob.glob(hw + "/temp1_input") if read(one).isdigit())])
        if time.monotonic() - self.card_said > 2:
            self.card_said = time.monotonic()
            self.card.append(card_state())

    def about(self):
        """In MB, MHz and degrees."""
        third = max(1, len(self.clocks) // 3)
        first, last = self.clocks[:third], self.clocks[-third:]
        swapped = (number(r"pswpout (\d+)", read("/proc/vmstat")) - self.swapped) * 4 >> 10
        return {"free_before": self.free[0], "free_least": min(self.free), "used_most": self.most, "swapped_out": swapped,
                "mhz_first": round(sum(first) / third) if first else 0, "mhz_last": round(sum(last) / third) if last else 0,
                "hottest": self.heat, "card": max(self.card, key=lambda said: number(r"^(\d+)", said), default="")}


def card_state():
    """Memory that is used and in all, clock, temperature and power, for the cards whose driver tells it."""
    if result.get("nvidia"):
        try:
            return subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,clocks.sm,temperature.gpu,power.draw",
                                   "--format=csv,noheader,nounits"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  universal_newlines=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return "; ".join("{}, {}".format(int(read(card + "/mem_info_vram_used") or 0) >> 20, int(read(card + "/mem_info_vram_total") or 0) >> 20)
                     for card in glob.glob("/sys/class/drm/card[0-9]/device") if read(card + "/mem_info_vram_total"))


def run(command, wait, variables, text=""):
    """(seconds, code or None if it took too long, what it said, what the computer did meanwhile). text is shown meanwhile."""
    out, start, watch, code, shown = WORK / "said.txt", time.monotonic(), Watch(), None, 0
    with open(str(out), "wb") as said:
        process = subprocess.Popen([str(part) for part in command], stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT,
                                   cwd=str(WORK), env=dict(os.environ, LC_ALL="C", **variables))
        try:
            while code is None and time.monotonic() - start < wait:
                try:
                    code = process.wait(0.02 if time.monotonic() - start < 1 else 0.1)
                except subprocess.TimeoutExpired:
                    if time.monotonic() - shown > 0.5:
                        shown = time.monotonic()
                        watch.look(process.pid)
                        if text:
                            print("\r{} {:.0f} s".format(text, shown - start), end="", flush=True)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    return time.monotonic() - start, code, out.read_bytes().decode("utf-8", "replace"), watch.about()


def facts_in(said):
    """What does the work and what it took, without the folders of this computer."""
    found = {}
    for line in said.splitlines():
        if TOLD.search(line):
            line = clean(line).strip()
            # Parakeet says its times after every piece, and only the last ones are for all of them.
            name = re.match(r"(.*?time) =", line)
            found[name[1] if name else line] = line
    return list(found.values())[:40]


def step(program, where, model, threads, length, places, wait, variables={}):
    """The seconds that it took, or None if it did not work."""
    global steps_done
    steps_done += 1
    parakeet = model == "parakeet"
    command = [program / ("parakeet-cli" if parakeet else "whisper-cli"), "-m", WORK / MODELS[model][0], "-otxt", "-t", threads]
    if parakeet:
        command += ["-ps"]
    else:
        command += ["-l", "en", *(["-ac", 768] if where == "processor" and length == 8 else [])]
    if where == "processor":
        command += ["-ng"]
    for number in range(places):
        sound = WORK / "{}-{}".format(length, number)
        command += ["-f", str(sound) + ".wav", *([] if parakeet else ["-of", sound])]
    if not parakeet:
        command += ["-ojf", "-dtw", MODELS[model][5], "-nfa"]
    text = "  [{} of about {}] {} on {}, {} thread{}, {} x {} s:".format(
        steps_done, max(steps_done, steps_planned), model.capitalize(), spoken(where),
        threads, "" if threads == 1 else "s", places, length)
    seconds, code, said, watch = run(command, wait, variables, text)
    # -9 is how Linux ends a program when the memory is full.
    memory = "ran out of memory" if code and (FULL.search(said) or code == -9) else \
        "short of memory" if watch["swapped_out"] > 50 else ""
    result["steps"].append({"where": where, "model": model, "threads": threads, "length": length, "places": places,
                            "seconds": round(seconds, 2), "code": code, "ended": code is not None, "memory": memory,
                            "watch": watch, "facts": facts_in(said)})
    save()
    said = "too slow, stopped" if code is None else "failed ({})".format(code) if code else "{:.1f} s".format(seconds)
    print("\r{} {}{}".format(text, said, ", " + memory if memory else ""), flush=True)
    return None if code or code is None else seconds


def spoken(where):
    return {"processor": "the processor", "vulkan all": "the graphics card"}.get(where, "graphics card " + where[-1])


def leave_out(model, where, steps, why):
    global steps_planned
    steps_planned -= steps
    note("{} was left out on {}, because {}.".format(model.capitalize(), spoken(where), why))


def does_not_fit(model):
    free = free_memory()
    return "it needs about {} MB of memory and only {} MB are free".format(NEEDS[model], free) if free < NEEDS[model] else ""


def on_processor(program):
    cores, threads = result["processor"]["cores"], result["processor"]["threads"]
    small, large = min(max(1, threads - 1), max(8, threads // 2)), max(1, threads - 1)      # as in the app
    several = sorted(some for some in {1, 2, 4, 6, 8, cores, 16, large, threads} if some <= threads)
    each = 0                # seconds for the work 1, as far as it is known
    for model, (*_, effort, _) in MODELS.items():
        guess, steps = each * effort, 2 if model in ("tiny", "base") else 3 + len(several)
        why = does_not_fit(model) or ("it would take too long" if guess * 3 > 240 or spent() > LIMIT else "")
        if why or not model_file(model):
            leave_out(model, "processor", steps, why or "it could not be downloaded")
            continue
        count = large if effort >= 5 else small
        places = max(3, min(12, int(60 / guess))) if guess else 12
        one = step(program, "processor", model, count, 8, 1, 400)
        both = one is not None and step(program, "processor", model, count, 8, places, 900)
        if not both:
            continue
        pace = max(0.01, (both - one) / (places - 1))
        if model != "parakeet":
            each = max(each, pace / effort)
        if model in ("small", "parakeet", "turbo"):
            if pace * 8 < 200:
                step(program, "processor", model, count, 28, 2, 400)
            for some in several:
                if spent() < LIMIT and (some > 1 or pace * count < 60):
                    step(program, "processor", model, some, 8, max(2, min(6, int(30 / pace))), 300)
    # The same as at the start, to see whether the computer gets slower when it is warm.
    if each and each * 3 * 12 < 200:
        step(program, "processor", "small", small, 8, 12, 400)
    seconds, code, said, _ = run([program / "whisper-bench", "-w", 2, "-t", cores], 90, {}, "  A short calculation without a model:")
    print()
    result["calculation"] = {"threads": cores, "seconds": round(seconds, 2), "code": code,
                             "lines": [line.strip() for line in said.splitlines() if "GFLOPS" in line]}
    save()


def on_card(program, where, variables):
    print("  The first start prepares the card.")
    step(program, where, "base", 4, 8, 1, 180, variables)
    quick = True
    for model in ("base", "small", "parakeet", "turbo"):
        steps, why = 2 if model == "base" else 3, "" if quick and spent() < 1.5 * LIMIT else "it would take too long"
        why = why or does_not_fit(model)
        if why or not model_file(model):
            leave_out(model, where, steps, why or "it could not be downloaded")
        elif step(program, where, model, 4, 8, 1, 180, variables) is not None:
            seconds = step(program, where, model, 4, 8, 12, 400, variables)
            quick = seconds is not None and seconds < 200
            if quick and model != "base":
                step(program, where, model, 4, 28, 4, 300, variables)


def on_cards(program):
    global steps_planned
    """The part for Vulkan is from llama.cpp, with exactly the same source as the one in whisper.cpp."""
    try:
        ctypes.CDLL("libvulkan.so.1")
    except OSError:
        note("There is no Vulkan here (libvulkan.so.1), so the graphics card was not measured.")
        return
    print("\nMeasuring the graphics card with Vulkan. The makers of whisper.cpp have no program for CUDA on Linux.")
    both = WORK / "program-vulkan-1.9.6"
    if not (both / "ready").exists():
        packed = get(VULKAN, "vulkan-1.9.6.tar.gz", "sha256", "19b60f00395a3f4954e46a5037695bc1d843404fc9d3124f82a612ecd8fbe9f0", 34)
        if not packed:
            return
        unpack(WORK / "program-1.9.6.tar.gz", both)
        unpack(packed, both, lambda name: name == "libggml-vulkan.so")
    if not model_file("base"):
        return
    step(both, "vulkan all", "base", 4, 8, 1, 180)
    found = {}
    for line in result["steps"][-1]["facts"]:
        one = re.match(r"ggml_vulkan: (\d+) = (.*)", line)
        if one:
            found[one[1]] = one[2]
    if not found:
        note("No graphics card that works with Vulkan was found.")
    steps_planned = steps_done + 12 * sum("llvmpipe" not in name for name in found.values())
    for place, name in found.items():
        if "llvmpipe" in name:          # this is the processor
            note("Vulkan only has the processor itself (llvmpipe).")
        else:
            on_card(both, "vulkan " + place, {"GGML_VK_VISIBLE_DEVICES": place})


def main():
    global target, steps_planned
    print("This measures how quick speech recognition is on this computer. It is for Audiothecary, a free app that prepares")
    print("audiobooks and finds their chapters by listening. It helps the app to say beforehand how long that takes.\n")
    print("It downloads up to 1.3 GB, takes 10 to 60 minutes, and removes the downloads at the end. Nothing is sent. The result")
    print("is a small file with the hardware and the speeds, without names or folders.\n")
    print("Please plug in the charger. You can stop with Ctrl+C and start this again, and it keeps what was downloaded.\n")
    look()
    about = result["processor"]
    short = re.sub(r"[^A-Za-z0-9]+", "-", re.sub(r"\(R\)|\(TM\)|CPU|Processor|with .*|@.*", "", about["name"])).strip("-")
    target = HERE / "unfinished-{}.json".format(short or "computer")       # until everything is measured
    save()
    print("  {}, {} cores, {} threads, {} GB of memory".format(about["name"], about["cores"], about["threads"], result["memory"]["gb"]))
    print("  {}, glibc {}".format(result["system"], result["glibc"]))
    for card in result["cards"]:
        print("  " + card)
    if platform.machine() != "x86_64":
        raise Stop("The speech programs are only made for 64-bit x86 processors, and this one is {}.".format(platform.machine()))
    version = tuple(int(part) for part in re.findall(r"\d+", result["glibc"])[:2])
    if version and version < OLDEST:
        raise Stop("This system is too old for the speech programs. They need glibc 2.34, such as in Linux Mint 21 or "
                   "Ubuntu 22.04, and this one has {}.".format(result["glibc"]))
    if result["battery"] == "on battery":
        input("\nThis laptop runs on its battery, and that makes it slower. Please plug it in and press Enter. ")
        look()
    WORK.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(str(WORK)).free < 3 << 30:
        note("There is less than 3 GB free, so some models may fail.")
    sound = get(SPEECH, "jfk.wav", "sha256", "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e", 1)
    packed = get(WHISPER, "program-1.9.6.tar.gz", "sha256", "a6199027fe5b4239c84171d2bca4c0ff44ec86a515494d5a39b237b212d429bd", 10)
    if not sound or not packed:
        raise Stop("The first files could not be downloaded. Is there an internet connection?")
    program = WORK / "program-1.9.6"
    if not (program / "ready").exists():
        unpack(packed, program)
    _, code, said, _ = run([program / "whisper-cli", "-h"], 60, {})
    if code:
        wrong = re.search(r"lib[\w.+-]*\.so[\w.]*(?=: cannot open)|`(GLIBC\w*_[\d.]+)'", said)
        raise Stop("The speech program does not start here. {}".format(
            "It misses {}.".format(wrong[0].strip("`'")) if wrong else "It ended with {}.".format(code)))
    pieces(sound)
    threads = about["threads"]
    several = len({some for some in (1, 2, 4, 6, 8, about["cores"], 16, threads - 1, threads) if 0 < some <= threads})
    steps_planned = 4 + 3 * (3 + several) + 1 + (13 if result["cards"] else 1)
    print("\nMeasuring the processor. Please do not use the computer meanwhile.")
    print("  12 x 8 s means that it listens to 12 pieces of 8 seconds.")
    on_processor(program)
    on_cards(program)
    result["complete"] = True


if __name__ == "__main__":
    if sys.version_info < (3, 6):
        sys.exit("This needs Python 3.6 or newer.")
    try:
        main()
        shutil.rmtree(str(WORK), ignore_errors=True)
    except Stop as stop:
        note(str(stop))
    except KeyboardInterrupt:
        print("\nIt was stopped. Start it again to go on, and it keeps what was downloaded.")
        sys.exit(1)
    result["minutes"] = round((time.monotonic() - began) / 60, 1)
    if target:
        save()
        if result.get("complete"):
            # The last part keeps two results of the same processor apart.
            final = target.with_name("{}-{:04x}.json".format(target.stem.replace("unfinished", "speed", 1), random.randrange(1 << 16)))
            os.replace(str(target), str(final))
            target = final
        print("\n{} Please send this file back:\n  {}".format("Done." if result.get("complete") else "It did not get to the end.", target))
