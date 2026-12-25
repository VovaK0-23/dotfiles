"""Desktop indicators and audio routing for the Qtile X11 session."""
import asyncio
import json
import math
import os
from pathlib import Path
import subprocess
import time

import psutil  # type: ignore[import-untyped]
from libqtile.widget.groupbox import GroupBox
from libqtile.utils import create_task
from libqtile.log_utils import logger

try:
    # The headset address lives in an untracked private.py next to this file.
    from private import ACCENTUM
except ImportError:
    ACCENTUM = ""


def pactl(*args):
    return subprocess.check_output(
        ["/usr/bin/pactl", "-f", "json", *args], text=True,
        stderr=subprocess.PIPE, timeout=4).strip()


def items(kind):
    return json.loads(pactl("list", kind))


def pause_players():
    # Pause only players that are currently playing. Never toggle or auto-resume.
    def bus(*args):
        return subprocess.check_output(["busctl", "--user", "--timeout=2s", *args],
                                       stderr=subprocess.DEVNULL, text=True, timeout=3)
    path = "/org/mpris/MediaPlayer2"
    iface = "org.mpris.MediaPlayer2.Player"
    try:
        players = bus("list", "--no-legend", "--no-pager").splitlines()
    except (OSError, subprocess.SubprocessError):
        return
    for line in players:
        if line.startswith("org.mpris.MediaPlayer2."):
            name = line.split()[0]
            try:
                if '"Playing"' in bus("get-property", name, path, iface, "PlaybackStatus"):
                    bus("call", name, path, iface, "Pause")
            except (OSError, subprocess.SubprocessError):
                continue


class Headphones:
    """Pre-mute idle fallbacks so a device removal cannot send them a loud first frame."""
    prefix = f"bluez_output.{ACCENTUM}."
    state_file = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))) / "qtile-acc.json"

    def __init__(self):
        self.lock = asyncio.Lock()
        try:
            self.state = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            self.state = {}
        self.last = self.state.copy()

    def save(self):
        if self.state != self.last:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state))
            tmp.replace(self.state_file)
            self.last = json.loads(json.dumps(self.state))

    def release(self, devices):
        for name in self.state.get("guarded", []):
            if name in devices and devices[name]["mute"]:
                pactl("set-sink-mute", name, "0")
        self.state = {}
        self.save()

    def update(self, selection=None):
        devices = {d["name"]: d for d in items("sinks")}
        if selection:
            pactl("set-default-sink", selection)
            if not selection.startswith(self.prefix):
                self.release(devices)
                return
        default = pactl("get-default-sink")
        if not devices:
            return
        headset = next((name for name in devices if name.startswith(self.prefix)), None)
        state = self.state
        if not headset and "volume" in state and not state.get("disconnected"):
            state["disconnected"] = True
            state["fallback"] = default
            self.save()
            pause_players()
        if state.get("disconnected"):
            # Explicitly choosing/unmuting a fallback takes priority over auto-return.
            if default in devices and default != headset and (
                    default != state.get("fallback") or
                    (default in state.get("guarded", []) and not devices[default]["mute"])):
                self.release(devices)
                return
            if not headset:
                return
            dev = devices[headset]
            levels = state["volume"]
            if len(levels) == len(dev["volume"]):
                pactl("set-sink-volume", headset, *map(str, levels))
            pactl("set-sink-mute", headset, str(int(state["mute"])))
            if headset != default:
                pactl("set-default-sink", headset)
            state.pop("disconnected", None)
            state.pop("fallback", None)
            self.save()
            return
        if headset and default == headset:
            state["volume"] = [c["value"] for c in devices[headset]["volume"].values()]
            state["mute"] = devices[headset]["mute"]
            guarded = state.setdefault("guarded", [])
            seen = state.setdefault("seen", [])
            for name, dev in devices.items():
                if not name.startswith("alsa_output.") or name in seen:
                    continue
                seen.append(name)
                if dev["state"] != "RUNNING" and not dev["mute"]:
                    pactl("set-sink-mute", name, "1")
                    guarded.append(name)
            self.save()
        elif headset and state and default in devices:
            self.release(devices)

    async def sync(self, selection=None):
        async with self.lock:
            await asyncio.to_thread(self.update, selection)


def stream_properties(stream, clients):
    # Telegram's OpenAL streams carry only node.name. Their client names the app and PID.
    return {**clients.get(str(stream.get("client")), {}), **stream["properties"]}


def audio_activity():
    hardware = {s["index"] for s in items("sources") if not s["name"].endswith(".monitor")}
    clients = {str(c["index"]): c["properties"] for c in items("clients")}
    listeners = set()
    for stream in items("source-outputs"):
        p = stream_properties(stream, clients)
        binary = p.get("application.process.binary", "")
        name = p.get("application.name") or binary or p.get("node.name") or "Unknown"
        if (stream.get("corked") or stream.get("source") not in hardware or
                binary in ("mic-peak", "pavucontrol", "pavucontrol-qt", "pavumeter", "volumeicon") or
                name in ("Qtile mic meter", "PulseAudio Volume Control") or
                p.get("media.role") in ("monitor", "Meter")):
            continue
        listeners.add(" ".join(name.split())[:22])
    audio = set()
    names = set()
    for stream in items("sink-inputs"):
        if stream.get("corked") or stream.get("mute"):
            continue
        p = stream_properties(stream, clients)
        for key in ("application.name", "application.process.binary", "node.name"):
            if p.get(key):
                names.add(p[key].lower())
        pid = str(p.get("application.process.id", ""))
        if pid.isdigit():
            audio.add(int(pid))
            try:
                audio.update(parent.pid for parent in psutil.Process(int(pid)).parents()[:3])
            except psutil.Error:
                pass
    return sorted(listeners), audio, names


def terminal_jobs(terminals):
    jobs = {}
    for pid, group in terminals:
        try:
            for shell in psutil.Process(pid).children():
                if shell.name() not in ("zsh", "bash", "fish", "sh"):
                    continue
                for child in shell.children():
                    if child.name() not in ("less", "vim", "nvim", "nano", "ssh", "tmux", "man"):
                        jobs[child.pid, child.create_time()] = group
        except psutil.Error:
            continue
    return jobs


class ActivityGroups(GroupBox):
    def __init__(self, palette, **kwargs):
        self.palette = palette
        self.completed = set()
        self.jobs = {}
        self.terminal_task = None
        super().__init__(name="groupbox", **kwargs)

    def timer_setup(self):
        self.terminal_task = create_task(self.watch_jobs())

    def finalize(self):
        if self.terminal_task:
            self.terminal_task.cancel()
        super().finalize()

    async def watch_jobs(self):
        while True:
            terminals = [(w.get_pid(), g.name) for g in self.groups for w in g.windows
                         if "Alacritty" in (w.get_wm_class() or ()) and w.get_pid()]
            jobs = await asyncio.to_thread(terminal_jobs, terminals)
            for (pid, start), group in self.jobs.items():
                if (pid, start) not in jobs and time.time() - start >= 10 and group not in jobs.values():
                    self.completed.add(group)
                    self.bar.draw()
            self.jobs = jobs
            await asyncio.sleep(3)

    def draw_at_default_position(self):
        sink = self.qtile.widgets_map.get("audio_sink")
        pids = getattr(sink, "audio_pids", set())
        names = getattr(sink, "audio_names", set())
        offset = self.margin_x
        ctx = self.drawer.ctx
        ctx.save()
        for g in self.groups:
            width = self.box_width([g])
            if g.screen:
                self.completed.discard(g.name)
            playing = any(w.get_pid() in pids or any(c.lower() in names for c in (w.get_wm_class() or ()))
                          for w in g.windows)
            for i, (show, color) in enumerate(((playing, "blue"), (self.group_has_urgent(g), "yellow"),
                                                 (g.name in self.completed, "green"))):
                if show:
                    self.drawer.set_source_rgb(self.palette[color])
                    ctx.arc(offset + width - 2, 5 + 7*i, 1.8, 0, math.tau)
                    ctx.fill()
            if any(w.fullscreen for w in g.windows):
                self.drawer.set_source_rgb(self.palette["fg"])
                ctx.rectangle(offset + 4, self.height - 2, width - 8, 1)
                ctx.fill()
            offset += width + self.spacing
        ctx.restore()
        super().draw_at_default_position()
