"""Desktop indicators for the Qtile bar."""
import asyncio
import json
import math
import subprocess
import time

import psutil  # type: ignore[import-untyped]
from libqtile.widget.groupbox import GroupBox
from libqtile.utils import create_task


def pactl(*args):
    return subprocess.check_output(
        ["/usr/bin/pactl", "-f", "json", *args], text=True,
        stderr=subprocess.PIPE, timeout=4).strip()


def items(kind):
    return json.loads(pactl("list", kind))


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
