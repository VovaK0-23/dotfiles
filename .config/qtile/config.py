# Copyright (c) 2010 Aldo Cortesi
# Copyright (c) 2010, 2014 dequis
# Copyright (c) 2012 Randall Ma
# Copyright (c) 2012-2014 Tycho Andersen
# Copyright (c) 2012 Craig Barnes
# Copyright (c) 2013 horsik
# Copyright (c) 2013 Tao Sauvage
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import asyncio
import json
import math
from pathlib import Path
import psutil  # type: ignore[import-untyped]
import xcffib
import xcffib.screensaver
import xcffib.xkb as xkb
import os
import re
import subprocess
import time

from typing import Dict, Union
from libqtile import bar, layout, widget, hook, qtile
from desktop_activity import ActivityGroups, Headphones, audio_activity, items
from libqtile.config import Click, Drag, DropDown, Group, IdleTimer, Key, Match, ScratchPad, Screen
from libqtile.lazy import lazy
from libqtile.log_utils import logger
from libqtile.widget.base import BackgroundPoll
from libqtile.utils import create_task
from libqtile.utils import guess_terminal, send_notification

try:
    # Device, VPN and project identifiers live in an untracked private.py next to this file.
    from private import ACCENTUM, NORDLAYER_GATEWAY, WORK_DIR
except ImportError:
    ACCENTUM = NORDLAYER_GATEWAY = WORK_DIR = ""

# One config serves both sessions. The login screen decides which one starts.
try:
    WAYLAND = qtile.core.name == "wayland"
except AttributeError:  # `qtile check` loads the config without a running session
    WAYLAND = False
SESSION = "wayland" if WAYLAND else "x11"
# A throwaway test instance must not start apps or act on the real session.
TESTING = bool(os.environ.get("QTILE_TEST"))

mod = "mod4"
terminal = guess_terminal()
home = os.path.expanduser("~")
scripts_path = home + "/.config/qtile/scripts/"

def output_volume(qtile, step):
    sink = qtile.widgets_map.get("audio_sink")
    if sink:
        create_task(sink.mute() if step is None else sink.adjust_volume(step))


if WAYLAND:
    def grab(area=""):
        # Save the picture and copy it to the clipboard.
        return ["sh", "-c", 'mkdir -p ~/Pictures/Screenshots && '
                'f=~/Pictures/Screenshots/$(date +%F_%H-%M-%S).png && '
                f'grim {area} "$f" && wl-copy < "$f" && notify-send Screenshot "$f"']
    screenshot = grab()
    screenshot_region = grab('-g "$(slurp)"')
    clipboard_history = ["sh", "-c", "cliphist list | rofi -dmenu -i -p Clipboard | cliphist decode | wl-copy"]
else:
    screenshot = "xfce4-screenshooter"
    screenshot_region = "xfce4-screenshooter -r"
    clipboard_history = "xfce4-clipman-history"


def show_keys(qtile):
    """List the key bindings in rofi."""
    names = {"mod4": "Super", "shift": "Shift", "control": "Ctrl", "mod1": "Alt"}
    rows = [(" + ".join([names.get(m, m) for m in k.modifiers] + [k.key]), k.desc)
            for k in keys if not k.key.isdigit() and not k.key.startswith(("Cyrillic_", "Ukrainian_"))]
    rows += [("Super + 1…0", "Switch to workspace"),
             ("Super + Shift + 1…0", "Move window to workspace and follow it")]
    width = max(len(combo) for combo, _ in rows)
    text = "\n".join(f"{combo:<{width}}   {desc}" for combo, desc in rows)
    # A fixed-width font keeps the two columns aligned.
    style = 'window {width: 760px;} listview {lines: 18;} element-text {font: "Source Code Pro 11";}'
    menu = subprocess.Popen(["rofi", "-dmenu", "-i", "-p", "Keys", "-theme-str", style],
                            stdin=subprocess.PIPE, text=True)
    menu.stdin.write(text)
    menu.stdin.close()


keys = [
    # A list of available commands that can be bound to keys can be found
    # at https://docs.qtile.org/en/latest/manual/config/lazy.html
    # Switch between windows
    Key([mod], "h", lazy.layout.left(), desc="Move focus to left"),
    Key([mod], "l", lazy.layout.right(), desc="Move focus to right"),
    Key([mod], "j", lazy.layout.down(), desc="Move focus down"),
    Key([mod], "k", lazy.layout.up(), desc="Move focus up"),
    Key([mod], "Tab", lazy.next_screen(), desc="Focus the other monitor"),
    Key([mod, "shift"], "Tab", lazy.layout.next(), desc="Move window focus to other window"),
    # Move windows between left/right columns or move up/down in current stack.
    # Moving out of range in Columns layout will create new column.
    Key([mod, "shift"], "h", lazy.layout.shuffle_left(), desc="Move window to the left"),
    Key([mod, "shift"], "l", lazy.layout.shuffle_right(), desc="Move window to the right"),
    Key([mod, "shift"], "j", lazy.layout.shuffle_down(), desc="Move window down"),
    Key([mod, "shift"], "k", lazy.layout.shuffle_up(), desc="Move window up"),
    # Flip layout for MONADTALL/MONADWIDE
    Key([mod, "shift"], "f", lazy.layout.flip(), desc="Flip layout"),
    # Grow window.
    Key([mod, "control"], "k", lazy.layout.grow(), desc="Increase current"),
    Key([mod, "control"], "j", lazy.layout.shrink(), desc="Decrease current"),
    # Toggle between different layouts as defined below
    Key([mod], "space", lazy.next_layout(), desc="Toggle between layouts"),
    Key([mod, "shift"], "Return", lazy.window.toggle_fullscreen(), desc="Toggle fullscreen on the focused window"),
    Key([mod, "shift"], "q", lazy.shutdown(), desc="Shutdown Qtile"),
    Key([mod, "shift"], "r", lazy.reboot(), desc="Reboot Qtile"),
    Key([mod], "q", lazy.window.kill(), desc="Kill focused window"),
    Key([mod], "r", lazy.reload_config(), desc="Reload the config"),
    Key([mod], "n", lazy.window.toggle_floating(), desc="Toggle floating on the focused window"),
    # Spawn
    Key([mod], "Return", lazy.spawn(terminal), desc="Launch terminal"),
    Key([mod], "w", lazy.spawn("rofi -show window"), desc="Window switcher"),
    Key([mod], "e", lazy.spawn("emacsclient -c"), desc="Emacs"),
    Key([mod], "p", lazy.spawn("pamac-manager"), desc="Package manager"),
    Key([mod], "d", lazy.spawn('rofi -show combi'), desc="App launcher"),
    Key([mod], "f", lazy.spawn("thunar"), desc="File manager"),
    Key([mod], "b", lazy.spawn("zen-browser"), desc="Browser"),
    Key([mod, "shift"], 'v', lazy.spawn("bash " + scripts_path + "xrandr_setup.sh -v " + SESSION), desc="Monitors: vertical layout"),
    Key([mod, "shift"], 'b', lazy.spawn("bash " + scripts_path + "xrandr_setup.sh -h " + SESSION), desc="Monitors: horizontal layout"),
    Key([mod, "shift"], 'm', lazy.spawn("bash " + scripts_path + "xrandr_setup.sh -m " + SESSION), desc="Monitors: main only"),

    # Use the bar widget's volume logic. amixer steps drift the stereo channels apart.
    Key([], "XF86AudioRaiseVolume", lazy.function(lambda q: output_volume(q, 5)), desc="Volume up"),
    Key([], "XF86AudioLowerVolume", lazy.function(lambda q: output_volume(q, -5)), desc="Volume down"),
    Key([], "XF86AudioMute", lazy.function(lambda q: output_volume(q, None)), desc="Mute output"),

    Key([], "XF86AudioPlay", lazy.spawn("playerctl play-pause"), desc="Play or pause"),
    Key([], "XF86AudioPause", lazy.spawn("playerctl play-pause"), desc="Play or pause"),
    Key([], "XF86AudioStop", lazy.spawn("playerctl stop"), desc="Stop playback"),
    Key([], "XF86AudioNext", lazy.spawn("playerctl next"), desc="Next track"),
    Key([], "XF86AudioPrev", lazy.spawn("playerctl previous"), desc="Previous track"),

    Key([mod], "grave", lazy.group["scratchpad"].dropdown_toggle("term"), desc="Drop-down terminal"),
    Key([mod], "Escape", lazy.spawn(scripts_path + "lock.sh"), desc="Lock the screen"),
    Key([mod], "u", lazy.next_urgent(), desc="Jump to the window that wants attention"),
    Key([mod], "a", lazy.screen.toggle_group(), desc="Back to the previous workspace"),
    Key([mod], "v", lazy.spawn(clipboard_history), desc="Clipboard history"),
    Key([mod], "F1", lazy.function(show_keys), desc="Show this list of keys"),

    Key([mod], "Print", lazy.spawn(screenshot), desc="Screenshot dialog" if not WAYLAND else "Screenshot the screen"),
    Key([], "Print", lazy.spawn(screenshot_region), desc="Screenshot a region"),
]

if WAYLAND:
    # Wayland has no setxkbmap. The layout widget switches layouts itself.
    keys += [
        Key(["control"], "Shift_R", lazy.function(lambda q: q.widgets_map["layout"].cycle(1)),
            desc="Next keyboard layout"),
        Key(["shift"], "Control_R", lazy.function(lambda q: q.widgets_map["layout"].cycle(1)),
            desc="Next keyboard layout"),
    ]
    # Wayland matches a binding against the active layout, so letter keys need
    # their Cyrillic twins to keep working in the Russian and Ukrainian layouts.
    cyrillic = {
        "q": "shorti", "w": "tse", "e": "u", "r": "ka", "t": "ie", "y": "en", "u": "ghe",
        "i": "sha", "o": "shcha", "p": "ze", "a": "ef", "s": "yeru", "d": "ve", "f": "a",
        "g": "pe", "h": "er", "j": "o", "k": "el", "l": "de", "z": "ya", "x": "che",
        "c": "es", "v": "em", "b": "i", "n": "te", "m": "softsign",
    }
    for key in list(keys):
        if key.key in cyrillic:
            twins = ["Cyrillic_" + cyrillic[key.key]] + (["Ukrainian_i"] if key.key == "s" else [])
            keys += [Key(key.modifiers, twin, *key.commands, desc=key.desc) for twin in twins]


group_labels = [
    "",
    "",
    "",
    "",
    "",
    "",
    "󰎄",
    "󰭹",
    "󰙯",
    "",
]

groups = [Group(name=i, label=group_labels[int(i) - 1]) for i in "1234567890"]

for i in groups:
    keys.extend(
        [
            # mod1 + letter of group = switch to group
            Key(
                [mod],
                i.name,
                lazy.group[i.name].toscreen(),
                desc="Switch to group {}".format(i.name),
            ),
            # mod1 + shift + letter of group = switch to & move focused window to group
            Key(
                [mod, "shift"],
                i.name,
                lazy.window.togroup(i.name, switch_group=True),
                desc="Switch to & move focused window to group {}".format(i.name),
            ),
            # Or, use below if you prefer not to switch to that group.
            # # mod1 + shift + letter of group = move focused window to group
            # Key([mod, "shift"], i.name, lazy.window.togroup(i.name),
            #     desc="move focused window to group {}".format(i.name)),
        ]
    )

# A terminal that drops down over any workspace. It hides again when it loses focus.
groups.append(ScratchPad("scratchpad", [
    DropDown("term", terminal + " --class dropdown", width=0.6, height=0.6, x=0.2, y=0.05,
             opacity=1, on_focus_lost_hide=True, warp_pointer=True),
]))

# Colors are from Tomorrow Night or Materia Red colorsheme (aur pkg materia-custom-accent-git)
colors: Dict[str, Dict[str, str]] = {
    # Normal colors
    "normal": {
        "bg": '#1d1f21',
        "fg": '#c5c8c6',
        "red":     '#cc6666',
        "green":   '#b5bd68',
        "yellow":  '#e6c547',
        "blue":    '#81a2be',
        "magenta": '#b294bb',
        "cyan":    '#70c0ba',
        "white":   '#373b41',
    },
    # Bright colors
    "bright": {
        "black":   '#666666', # bright black is grey
        "red":     '#ff3334',
        "green":   '#9ec400',
        "yellow":  '#f0c674',
        "magenta": '#b77ee0',
        "cyan":    '#54ced6',
        "white":   '#282a2e',
    }
}

layouts = [
    layout.MonadTall(
        margin=5, border_width=4,
        border_focus=colors["normal"]["red"],
        border_normal=colors["bright"]["black"],
        single_border_width= 0, ratio=0.75
    ),
    layout.MonadWide(
        margin=5, border_width=4,
        border_focus=colors["normal"]["red"],
        border_normal=colors["bright"]["black"],
        single_border_width= 0, ratio=0.75
    ),
    layout.Max(),
    layout.TreeTab(),
    # Try more layouts by unleashing below layouts.
    # layout.Stack(num_stacks=2),
    # layout.Bsp(),
    # layout.Matrix(),
    # layout.RatioTile(),
    # layout.Tile(),
    # layout.TreeTab(),
    # layout.VerticalTile(),
    # layout.Zoomy(),
]

widget_defaults = dict(
    font="Source Code Pro",
    fontsize=12,
    padding=2,
    foreground=colors["normal"]["fg"],
    background=colors["normal"]["bg"]
)

extension_defaults = widget_defaults.copy()


class Language(widget.TextBox):
    """Show the active XKB layout and keep the session keymap after a keyboard reconnects."""
    device = xkb.ID.UseCoreKbd
    connection = None
    layouts: tuple[str, ...] = ("us",)
    keymap = None  # (setxkbmap settings, compiled symbols) last seen in agreement
    check = None
    restored = 0.0
    optional = "pl"  # middle click adds or removes it, so daily cycling stays short

    def __init__(self):
        super().__init__(text="us", name="layout", font="Noto Sans Bold",
                         fontsize=14, foreground=colors["normal"]["red"])
        self.add_callbacks({"Button1": lambda: self.cycle(1),
                            "Button2": self.toggle_optional,
                            "Button3": lambda: self.cycle(-1)})

    def toggle_optional(self):
        _, _, layouts, _, options = self.settings()
        names = [name for name in layouts.split(",") if name]
        if self.optional in names:
            names.remove(self.optional)
        else:
            names.append(self.optional)
        subprocess.Popen(["setxkbmap", "-layout", ",".join(names), "-variant", "",
                          "-option", "", "-option", options])

    def timer_setup(self):
        self.close_listener()
        self.connection = xcffib.connect()
        self.keyboard = self.connection(xkb.key)
        self.keyboard.UseExtension(1, 0).reply()
        self.root = self.connection.get_setup().roots[0].root
        name = "_XKB_RULES_NAMES"
        self.names_atom = self.connection.core.InternAtom(False, len(name), name).reply().atom
        group = xkb.StatePart.GroupState
        new_keyboard = xkb.EventType.NewKeyboardNotify
        self.keyboard.SelectEvents(self.device, xkb.EventType.StateNotify | new_keyboard,
                                   0, new_keyboard, 0, 0, [group, group])
        self.loop = asyncio.get_running_loop()
        self.loop.add_reader(self.connection.get_file_descriptor(), self.refresh)
        self.keymap = None
        self.refresh()
        self.check_keymap()

    def settings(self):
        # setxkbmap stores rules, model, layout, variant and options on the root window.
        value = self.connection.core.GetProperty(
            False, self.root, self.names_atom, 0, 0, 1024).reply().value.to_string()
        return tuple((value.split("\0") + [""] * 5)[:5])

    def symbols(self):
        atom = self.keyboard.GetNames(self.device, xkb.NameDetail.Symbols).reply().symbolsName
        return self.connection.core.GetAtomName(atom).reply().name.to_string()

    def refresh(self):
        # XKB multiplexes events on one opcode. Read the actual state after a change.
        changed = False
        while (event := self.connection.poll_for_event()) is not None:
            changed = changed or isinstance(event, xkb.NewKeyboardNotifyEvent)
        if changed and not self.check:
            # setxkbmap loads the keymap before it stores its settings. Wait for both.
            self.check = self.timeout_add(0.5, self.check_keymap)
        self.show()

    def show(self):
        self.layouts = tuple(filter(None, self.settings()[2].split(","))) or ("us",)
        group = self.keyboard.GetState(self.device).reply().group
        self.update(self.layouts[group] if group < len(self.layouts) else "??")

    def check_keymap(self):
        self.check = None
        if self.finalized or self.connection is None:
            return
        settings, symbols = self.settings(), self.symbols()
        # X gives a reconnected keyboard the system layout. The stored settings stay
        # the same while the compiled keymap changes, so apply them again.
        if (self.keymap and self.keymap[0] == settings and self.keymap[1] != symbols and
                time.monotonic() - self.restored > 5):
            self.restored = time.monotonic()
            self.keymap = None
            rules, model, layouts, variants, options = settings
            logger.warning("Keyboard layout was reset to %s. Restoring %s.", symbols, layouts)
            subprocess.Popen(["setxkbmap", "-rules", rules, "-model", model, "-layout", layouts,
                              "-variant", variants, "-option", "", "-option", options])
        else:
            self.keymap = (settings, symbols)
        self.show()

    def cycle(self, step):
        group = self.keyboard.GetState(self.device).reply().group
        target = (group + step) % len(self.layouts)
        self.keyboard.LatchLockState(self.device, 0, 0, True, target, 0, False, 0)
        self.connection.flush()

    def close_listener(self):
        if self.check:
            self.check.cancel()
            self.check = None
        if self.connection is not None:
            self.loop.remove_reader(self.connection.get_file_descriptor())
            self.connection.disconnect()
            self.connection = None

    def finalize(self):
        self.close_listener()
        super().finalize()


class WaylandLanguage(widget.TextBox):
    """Show the keyboard layout on Wayland and switch it, since nothing else can there."""
    layouts = ["us", "ru", "ua"]
    optional = "pl"  # middle click adds or removes it, so daily cycling stays short
    index = 0

    def __init__(self):
        super().__init__(text="us", name="layout", font="Noto Sans Bold",
                         fontsize=14, foreground=colors["normal"]["red"])
        self.layouts = list(self.layouts)
        self.add_callbacks({"Button1": lambda: self.cycle(1),
                            "Button2": self.toggle_optional,
                            "Button3": lambda: self.cycle(-1)})

    def timer_setup(self):
        self.cycle(0)

    def cycle(self, step):
        self.index = (self.index + step) % len(self.layouts)
        self.qtile.core.set_keymap(self.layouts[self.index])
        self.update(self.layouts[self.index])

    def toggle_optional(self):
        if self.optional in self.layouts:
            self.layouts.remove(self.optional)
        else:
            self.layouts.append(self.optional)
        self.cycle(0)


class ScreenCapture(BackgroundPoll):
    """X11 has no universal capture event. Combine app and PipeWire signals."""
    monitor = None
    sharing = False

    def __init__(self):
        super().__init__(text="", name="screen_capture", foreground="#ff4545",
                         fontsize=17, padding=0, update_interval=3)

    def timer_setup(self):
        super().timer_setup()
        self.monitor = create_task(self.watch_video())

    def finalize(self):
        if self.monitor:
            self.monitor.cancel()
        super().finalize()

    @staticmethod
    def screen_node(info):
        props = info.get("props", {})
        role = str(props.get("media.role", "")).lower()
        name = str(props.get("node.name", "")).lower()
        return (info.get("state") == "running" and
                "Video" in str(props.get("media.class", "")) and
                (role in ("screen", "screencast", "screenshare") or
                 any(s in name for s in ("screencast", "screen-cast", "xdg-desktop-portal"))))

    async def watch_video(self):
        while True:
            nodes = {}
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pw-dump", "-N", "-m", stdout=asyncio.subprocess.PIPE, limit=8 << 20)
                while True:
                    data = await proc.stdout.readuntil(b"\n]\n")
                    for obj in json.loads(data):
                        key = obj["id"]
                        if obj.get("info") is None:
                            nodes.pop(key, None)
                        elif obj.get("type") == "PipeWire:Interface:Node" or key in nodes:
                            nodes.setdefault(key, {}).update(obj["info"])
                    active = any(self.screen_node(info) for info in nodes.values())
                    if active != self.sharing:
                        self.sharing = active
                        self.force_update()
            except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                self.sharing = False
            finally:
                if proc and proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            await asyncio.sleep(5)

    @staticmethod
    def obs_active(log):
        return any(log.rfind(f"==== {mode} Start") > log.rfind(f"==== {mode} Stop")
                   for mode in ("Recording", "Streaming"))

    @classmethod
    def recording(cls):
        for process in psutil.process_iter(["name"]):
            name = process.info["name"]
            if name not in ("obs", "obs-studio", "ffmpeg", "avconv", "gpu-screen-reco"):
                continue
            try:
                if process.uids().real != os.getuid():
                    continue
                if name in ("obs", "obs-studio"):
                    for file in process.open_files():
                        if "/obs-studio/logs/" in file.path and file.path.endswith(".txt"):
                            if cls.obs_active(Path(file.path).read_text(errors="replace")):
                                return True
                elif name in ("ffmpeg", "avconv") and "x11grab" in process.cmdline():
                    return True
                elif name == "gpu-screen-reco" and "-r" not in process.cmdline():
                    return True
            except (psutil.Error, OSError):
                continue
        return False

    async def apoll(self):
        titles = ("is sharing your screen", "is sharing a window", "you are screen sharing",
                  "is sharing your entire screen", "screen sharing indicator")
        visible = any(any(t in (w.name or "").lower() for t in titles)
                      for w in self.qtile.windows_map.values() if hasattr(w, "name"))
        return " ● " if self.sharing or visible or await asyncio.to_thread(self.recording) else ""


class AudioDevice(widget.TextBox):
    """Show the default PipeWire device and select it through rofi."""
    watcher = None
    selecting = False

    def __init__(self, kind, icon):
        self.kind = kind
        self.symbol = icon
        super().__init__(text=icon, name="audio_" + kind, padding=5, markup=False,
                         font="SauceCodePro Nerd Font", fontsize=13,
                         foreground=colors["normal"]["blue"])
        self.add_callbacks({"Button1": self.choose,
                            "Button3": lambda: create_task(self.mute())})
        if kind == "source":
            self.add_callbacks({"Button2": self.toggle_meter})
        else:
            self.headphones = Headphones()
            self.volume_lock = asyncio.Lock()
            self.add_callbacks({
                "Button4": lambda: create_task(self.adjust_volume(2)),
                "Button5": lambda: create_task(self.adjust_volume(-2)),
            })

    listeners = ()
    audio_pids: frozenset[int] = frozenset()
    audio_names: frozenset[str] = frozenset()
    activity_task = None
    mixer_until = 0.0

    def open_mixer(self):
        for win in self.qtile.windows_map.values():
            if getattr(win, "group", None) and is_mixer(win):
                # A second click closes the mixer.
                self.mixer_until = 0
                win.kill()
                return
        self.mixer_until = time.monotonic() + 10
        self.qtile.spawn("pavucontrol --tab=1")

    def position_mixer(self, win):
        self.mixer_until = 0
        screen = self.bar.screen
        if win.group != screen.group:
            win.togroup(screen.group.name)
        win.minimized = False
        win.fullscreen = False
        win.floating = True
        width, height = min(730, screen.width - 16), min(530, screen.dheight - 16)
        x = self.bar.x + self.offsetx + self.width // 2 - width // 2
        x = max(screen.x + 8, min(x, screen.x + screen.width - width - 8))
        # tweak_float is X11-only. These commands place a floating window on both backends.
        win.set_size_floating(width, height)
        win.set_position_floating(x, screen.dy + 4)
        win.bring_to_front()
        screen.group.focus(win, warp=False)

    def update_streams(self):
        if not self.activity_task or self.activity_task.done():
            self.activity_task = create_task(self.read_streams())
        else:
            self.streams_changed = True

    async def read_streams(self):
        while True:
            self.streams_changed = False
            await asyncio.sleep(.15)
            try:
                listeners, pids, names = await asyncio.to_thread(audio_activity)
                source = self.qtile.widgets_map["audio_source"]
                if listeners != source.listeners:
                    source.listeners = listeners
                    await source.refresh()
                if pids != self.audio_pids or names != self.audio_names:
                    self.audio_pids, self.audio_names = pids, names
                    for screen in self.qtile.screens:
                        if screen.top and screen.top.qtile:
                            screen.top.draw()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                logger.exception("Could not read audio activity")
            if not self.streams_changed:
                return

    def button_press(self, x, y, button):
        # A left click on the speaker and volume at the end of the output label opens the mixer.
        if self.kind == "sink" and button == 1 and self.text.endswith("%"):
            suffix = " ".join(self.text.rsplit(" ", 2)[-2:])
            width, _ = self.drawer.max_layout_size([suffix], self.font, self.fontsize)
            if x >= self.width - self.padding - width:
                self.open_mixer()
                return
        super().button_press(x, y, button)

    @staticmethod
    def output_percent(device):
        # PulseAudio's 100% reference is 65536. Use the quieter stereo channel.
        return round(min(ch["value"] for ch in device["volume"].values()) * 100 / 65536)

    def set_step(self, delta):
        name = self.pactl("get-default-sink")
        for device in self.devices():
            if device["name"] == name:
                target = max(0, min(100, self.output_percent(device) + delta))
                # One absolute value per channel avoids relative stereo drift.
                levels = [f"{target}%"] * len(device["volume"])
                self.pactl("set-sink-volume", str(device["index"]), *levels)
                return

    async def adjust_volume(self, delta):
        # Serialize fast wheel events so each reads the previous step's result.
        async with self.volume_lock:
            if self.finalized:
                return
            try:
                await asyncio.to_thread(self.set_step, delta)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                logger.exception("Could not adjust output volume")

    meter_task = None
    meter_device = None
    meter_enabled = True
    level = 0

    def calculate_length(self):
        # Reserve the level bars only while the meter is drawn.
        meter = self.kind == "source" and self.meter_enabled and self.meter_device
        return super().calculate_length() + (21 if meter else 0)

    def draw_at_default_position(self):
        if self.kind == "source" and self.meter_enabled and self.meter_device:
            ctx = self.drawer.ctx
            ctx.save()
            for i, color in enumerate(("#78b9ad", "#71d7ab", "#88ec96", "#ffe072", "#ff735c")):
                self.drawer.set_source_rgb(color if self.level > i else "#50575d")
                ctx.rectangle(self.width - 24 + i * 4, self.height // 2 + 7 - (4 + 3*i),
                              3, 4 + 3*i)
                ctx.fill()
            ctx.restore()
        super().draw_at_default_position()

    def toggle_meter(self):
        self.meter_enabled = not self.meter_enabled
        self.sync_meter(self.meter_device)

    def sync_meter(self, device):
        if self.meter_task:
            self.meter_task.cancel()
            self.meter_task = None
        self.meter_device = device
        self.level = 0
        if self.meter_enabled and device:
            self.meter_task = create_task(self.watch_peaks(device))
        if not self.finalized:
            # The widget width changes with the meter, so lay out the whole bar.
            self.bar.draw()

    def show_peak(self, peak):
        # Fast attack and a short decay. Ignore the room noise floor.
        db = 20 * math.log10(max(peak, 1e-6))
        bars = sum(db >= limit for limit in (-53, -42, -32, -21, -8))
        level = max(bars, self.level - 1)
        if level != self.level:
            self.level = level
            self.draw()

    async def watch_peaks(self, device):
        while True:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    scripts_path + "mic-peak", device, stdout=asyncio.subprocess.PIPE)
                while True:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=0.4)
                    if not line:
                        break
                    self.show_peak(float(line))
            except (OSError, ValueError, asyncio.TimeoutError):
                pass
            finally:
                if proc and proc.returncode is None:
                    try:
                        proc.terminate()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
            self.level = 0
            self.draw()
            await asyncio.sleep(2)

    @staticmethod
    def pactl(*args):
        return subprocess.check_output(
            ["/usr/bin/pactl", "-f", "json", *args], text=True,
            stderr=subprocess.PIPE, timeout=5).strip()

    def devices(self):
        items = json.loads(self.pactl("list", self.kind + "s"))
        return [d for d in items if not d["name"].endswith(".monitor")]

    @staticmethod
    def label(device):
        default = device["name"]
        desc = device["description"]
        if "Scarlett" in desc:
            for key, label in (("__Mic1__", "Mic 1"), ("__Mic2__", "Mic 2"),
                               ("__Line2__", "In 3+4")):
                if key in default:
                    return label
            return "Scarlett"
        if "hdmi" in default:
            return "HDMI"
        return desc.split()[0][:12]

    @staticmethod
    def battery(device):
        path = device["properties"].get("api.bluez5.path")
        if not path:
            return ""
        try:
            result = subprocess.check_output(
                ["busctl", "--system", "get-property", "org.bluez", path,
                 "org.bluez.Battery1", "Percentage"], text=True,
                stderr=subprocess.DEVNULL, timeout=3)
            percent = int(result.split()[1])
            icon = ("\uf244", "\uf243", "\uf242", "\uf241", "\uf240")[min(4, (percent + 12) // 25)]
            # The icon is wider than one cell, so it needs two spaces before the number.
            return f" {icon}  {percent}%"
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return ""

    def battery_ready(self, path):
        try:
            subprocess.check_output(
                ["busctl", "--system", "get-property", "org.bluez", path,
                 "org.bluez.Battery1", "Percentage"],
                stderr=subprocess.DEVNULL, timeout=3)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    async def reconnect_device(self, path):
        # A plain HFP profile connect can leave Battery1 missing after a bad reconnect.
        # Dropping the link and connecting again brought the reading back.
        for method in ("Disconnect", "Connect"):
            proc = await asyncio.create_subprocess_exec(
                "busctl", "--system", "--timeout=20s", "call", "org.bluez", path,
                "org.bluez.Device1", method,
                stdout=subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, error = await proc.communicate()
            if proc.returncode:
                logger.warning("ACCENTUM %s: %s", method,
                               error.decode(errors="replace").strip())
            await asyncio.sleep(2)

    # ACCENTUM reports charge over HFP, even when playback uses A2DP.
    accentum = "dev_" + ACCENTUM
    battery_retry = None
    retried_sink = None
    last_charge = ""
    last_charge_time = 0.0
    percent = 0

    def missing_profile(self, index):
        default = self.pactl("get-default-sink")
        for device in self.devices():
            path = device["properties"].get("api.bluez5.path", "")
            if (device["index"] != index or device["name"] != default or
                    not path.endswith("/" + self.accentum) or self.battery(device)):
                continue
            cards = json.loads(self.pactl("list", "cards"))
            for card in cards:
                if card["properties"].get("api.bluez5.path") != path:
                    continue
                # The headset profile can stay listed while BlueZ has dropped Battery1.
                if card["active_profile"].startswith("a2dp-sink"):
                    return path
        return None

    async def restore_battery(self, index):
        # A ConnectProfile call can return while BlueZ is still negotiating.
        # Only a fresh Battery1 reading counts as recovery.
        delays = (5, 8, 8, 8, 10, 15, 30, 60, 180, 300)
        attempt = 0
        while not self.finalized and self.retried_sink == index:
            await asyncio.sleep(delays[min(attempt, len(delays) - 1)])
            attempt += 1
            try:
                path = await asyncio.to_thread(self.missing_profile, index)
                if self.finalized or self.retried_sink != index:
                    return
                if path:
                    proc = await asyncio.create_subprocess_exec(
                        "busctl", "--system", "--timeout=15s", "call", "org.bluez", path,
                        "org.bluez.Device1", "ConnectProfile", "s",
                        "0000111e-0000-1000-8000-00805f9b34fb",
                        stdout=subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                    _, error = await proc.communicate()
                    if proc.returncode:
                        logger.warning("ACCENTUM profile attempt %d: %s", attempt,
                                       error.decode(errors="replace").strip())
                    await asyncio.sleep(2)
                    # HFP reconnect is not enough when BlueZ kept the old battery path.
                    if not await asyncio.to_thread(self.battery_ready, path):
                        await self.reconnect_device(path)
                await self.refresh()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                logger.exception("Could not check ACCENTUM battery")

    def display(self):
        default = self.pactl("get-default-" + self.kind)
        for device in self.devices():
            if device["name"] == default:
                label = self.label(device)
                missing = None
                if self.kind == "sink":
                    charge = self.battery(device)
                    path = device["properties"].get("api.bluez5.path", "")
                    if path.endswith("/" + self.accentum):
                        if charge:
                            self.last_charge = charge
                            self.last_charge_time = time.monotonic()
                        else:
                            missing = device["index"]
                            # Never count a cached reading as a successful retry.
                            if self.last_charge and time.monotonic() - self.last_charge_time < 600:
                                icon, percent = self.last_charge.rsplit(" ", 1)
                                charge = f"{icon} ~{percent}"
                            else:
                                charge = " \uf244  …"
                    label += charge
                    self.percent = self.output_percent(device)
                return label, device["mute"], default, missing
        return "—", False, None, None

    async def refresh(self):
        label, muted, device, missing = await asyncio.to_thread(self.display)
        if self.finalized:
            return
        if missing != self.retried_sink or (missing is not None and
                (self.battery_retry is None or self.battery_retry.done())):
            if self.battery_retry and self.battery_retry != asyncio.current_task():
                self.battery_retry.cancel()
            self.retried_sink = missing
            self.battery_retry = (create_task(self.restore_battery(missing))
                                  if missing is not None else None)
        color = colors["normal"]["red"] if muted else colors["normal"]["blue"]
        if self.kind == "source" and self.listeners:
            if not muted:
                color = colors["normal"]["yellow"]
            extra = len(self.listeners) - 2
            label += " · " + ", ".join(self.listeners[:2]) + (f" +{extra}" if extra > 0 else "")
        if self.foreground != color:
            self.set_font(foreground=color)
        if self.kind == "source":
            target = None if muted else device
            if target != self.meter_device:
                self.sync_meter(target)
        if self.kind == "source":
            icon = "\uf131" if muted else self.symbol
            self.update(f"{icon} {label}")
        elif device is None:
            self.update(label)
        else:
            # The speaker follows the level and is crossed out when muted.
            quiet = "\U000f057f" if self.percent == 0 else "\U000f0580"
            icon = "\U000f0581" if muted else "\U000f057e" if self.percent >= 50 else quiet
            self.update(f"{label}  {icon} {self.percent}%")

    async def mute(self):
        try:
            await asyncio.to_thread(self.pactl, f"set-{self.kind}-mute",
                                    f"@DEFAULT_{self.kind.upper()}@", "toggle")
            await self.refresh()
        except (OSError, ValueError, subprocess.SubprocessError):
            logger.exception("Could not toggle mute for %s", self.kind)

    def timer_setup(self):
        if self.kind == "sink":
            self.watcher = create_task(self.watch())

    async def watch(self):
        # Subscribe once for both labels, routing and stream activity.
        while True:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    "/usr/bin/pactl", "subscribe", stdout=asyncio.subprocess.PIPE,
                    env=dict(os.environ, LC_ALL="C"))
                sink, source = self, self.qtile.widgets_map["audio_source"]
                self.update_streams()
                await self.headphones.sync()
                await asyncio.gather(sink.refresh(), source.refresh())
                next_battery = time.monotonic() + 60
                while True:
                    try:
                        line = await asyncio.wait_for(proc.stdout.readline(),
                                                      max(0, next_battery - time.monotonic()))
                    except asyncio.TimeoutError:
                        await sink.refresh()
                        next_battery = time.monotonic() + 60
                        continue
                    if not line:
                        break
                    if b"on source-output " in line or b"on sink-input " in line:
                        self.update_streams()
                        continue
                    if b"on server " in line or b"on sink " in line:
                        await self.headphones.sync()
                    if b"on server " in line:
                        await asyncio.gather(sink.refresh(), source.refresh())
                    elif b"on card " in line:
                        await sink.refresh()
                    elif b"on source " in line:
                        await source.refresh()
                    elif b"on sink " in line:
                        await sink.refresh()
            except (OSError, ValueError, subprocess.SubprocessError, KeyError):
                self.update(self.symbol + " —")
            finally:
                if proc and proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            await asyncio.sleep(3)

    def finalize(self):
        if self.activity_task:
            self.activity_task.cancel()
        if self.battery_retry:
            self.battery_retry.cancel()
            self.battery_retry = None
        if self.meter_task:
            self.meter_task.cancel()
            self.meter_task = None
        if self.watcher:
            self.watcher.cancel()
            self.watcher = None
        super().finalize()

    def choose(self):
        if not self.selecting:
            self.selecting = True
            create_task(self.select_device())

    def menu(self):
        items = self.devices()
        if not items:
            raise ValueError("No devices available")
        default = self.pactl("get-default-" + self.kind)
        active = next((i for i, d in enumerate(items) if d["name"] == default), -1)
        title = "Audio output" if self.kind == "sink" else "Audio input"
        args = ["/usr/bin/rofi", "-dmenu", "-i", "-no-custom", "-format", "i",
                "-p", title, "-lines", str(len(items))]
        if active >= 0:
            args += ["-selected-row", str(active), "-a", str(active)]
        result = subprocess.run(args, input="\n".join(d["description"] for d in items),
                                text=True, capture_output=True)
        if result.returncode == 0:
            target = items[int(result.stdout)]["name"]
            return target
        elif result.returncode != 1:
            raise ValueError("Device menu failed")

    async def select_device(self):
        try:
            target = await asyncio.to_thread(self.menu)
            if target and self.kind == "sink":
                await self.headphones.sync(target)
            elif target:
                await asyncio.to_thread(self.pactl, "set-default-source", target)
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            send_notification("Audio", "Could not switch devices. Check audio settings.")
        finally:
            self.selecting = False


class NordLayer(BackgroundPoll):
    gateway = NORDLAYER_GATEWAY
    busy = False

    def __init__(self):
        self.lock = asyncio.Lock()
        super().__init__(name="nordlayer", font="SauceCodePro Nerd Font",
                         fontsize=17, padding=7, markup=True, update_interval=5)
        self.add_callbacks({
            "Button1": lambda: self.toggle("timed"),
            "Button3": lambda: self.toggle("permanent"),
        })

    @staticmethod
    def icon(color, glyph):
        return f'<span foreground="{colors["normal"][color]}">{glyph}</span>'

    @staticmethod
    def cli(*args):
        return subprocess.check_output(
            ["/usr/bin/nordlayer", "--silent", *args], text=True,
            stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30
        )

    def status(self):
        for line in self.cli("status").splitlines():
            if line.startswith("VPN:"):
                return line[4:].strip().lower()
        return "unknown"

    timer = "qtile-nordlayer.timer"

    @staticmethod
    def system(*args):
        return subprocess.check_output(args, text=True, stderr=subprocess.PIPE,
                                       timeout=8).strip()

    deadline = 0
    countdown = None

    def timed(self):
        timers = json.loads(self.system("/usr/bin/systemctl", "--user", "list-timers",
                                        "--output=json", self.timer))
        self.deadline = (timers[0].get("next") or 0) / 1_000_000 if timers else 0
        return bool(self.deadline)

    def remaining(self):
        seconds = max(0, math.ceil(self.deadline - time.time()))
        minutes, seconds = divmod(seconds, 60)
        return self.icon("green", f'\uf023 <span size="small">{minutes:02}:{seconds:02}</span>')

    def tick_countdown(self):
        self.countdown = None
        if not self.finalized and not self.busy:
            self.update(self.remaining())
            if self.deadline > time.time():
                self.countdown = self.timeout_add(1, self.tick_countdown)
            else:
                self.force_update()

    def stop_countdown(self):
        if self.countdown:
            self.countdown.cancel()
            self.countdown = None

    def cancel_timer(self):
        self.system("/usr/bin/systemctl", "--user", "stop", self.timer)

    def start_timer(self):
        self.system("/usr/bin/systemd-run", "--user", "--collect",
                    "--unit=" + self.timer.removesuffix(".timer"),
                    "--on-calendar=@" + str(int(time.time()) + 1800),
                    "--timer-property=AccuracySec=1s",
                    "/usr/bin/nordlayer", "--silent", "disconnect")

    def current_mode(self):
        state = self.status()
        if state.startswith("connected"):
            return "timed" if self.timed() else "permanent"
        if state in ("not connected", "disconnected"):
            if self.timed():
                self.cancel_timer()
            return "off"
        if state.startswith(("connecting", "disconnecting", "reconnecting")):
            return "busy"
        return "unknown"

    async def apoll(self):
        if self.busy:
            return self.text
        try:
            async with self.lock:
                mode = await self.qtile.run_in_executor(self.current_mode)
        except (OSError, subprocess.SubprocessError):
            mode = "unknown"
        if self.busy:
            return self.text
        if mode == "timed":
            if not self.countdown and self.deadline > time.time():
                self.countdown = self.timeout_add(1, self.tick_countdown)
            return self.remaining()
        self.stop_countdown()
        color, glyph = {
            "permanent": ("green", "\uf023"),
            "off": ("red", "\uf09c"),
            "busy": ("yellow", "\uf110"),
            "unknown": ("yellow", "\uf059"),
        }[mode]
        return self.icon(color, glyph)

    def toggle(self, requested):
        if not self.busy:
            self.stop_countdown()
            self.busy = True
            self.update(self.icon("yellow", "\uf110"))
            create_task(self.switch(requested))

    def change_mode(self, requested):
        mode = self.current_mode()
        if mode in ("unknown", "busy"):
            return "VPN status is changing or unavailable."
        if mode == requested:
            self.cli("disconnect")
            if mode == "timed":
                self.cancel_timer()
        elif requested == "timed":
            self.start_timer()
            if mode == "off":
                try:
                    self.cli("connect", self.gateway)
                except (OSError, subprocess.SubprocessError):
                    if self.status() in ("not connected", "disconnected"):
                        self.cancel_timer()
                    raise
        elif mode == "timed":
            self.cancel_timer()
        else:
            self.cli("connect", self.gateway)

    async def switch(self, requested):
        try:
            async with self.lock:
                message = await self.qtile.run_in_executor(self.change_mode, requested)
            if message:
                send_notification("NordLayer", message)
        except (OSError, subprocess.SubprocessError):
            send_notification("NordLayer", "Could not change VPN mode. Check NordLayer and the timer.")
        finally:
            self.busy = False
            if not self.finalized:
                self.force_update()


class Updates(BackgroundPoll):
    """Show how many packages can be upgraded, and whether they have waited long enough."""

    # A fresh batch can still be replaced. A week is long enough to install it.
    wait_hours = 7 * 24

    def __init__(self):
        super().__init__(name="updates", font="SauceCodePro Nerd Font", fontsize=14,
                         padding=6, markup=True, update_interval=1800)
        self.add_callbacks({"Button1": self.open})

    @staticmethod
    def age_hours(line):
        match = re.search(r"\[(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?\]\s*$", line)
        if not match:
            return 0
        days, hours, minutes = (int(part or 0) for part in match.groups())
        return days * 24 + hours + minutes / 60

    def pending(self):
        # yay lists both repository and AUR upgrades, with how long each one has waited.
        result = subprocess.run(["/usr/bin/yay", "-Qu"], capture_output=True, text=True, timeout=90)
        lines = [line for line in result.stdout.splitlines() if " -> " in line]
        oldest = max((self.age_hours(line) for line in lines), default=0)
        return len(lines), oldest

    async def apoll(self):
        if TESTING:
            return ""
        try:
            count, oldest = await asyncio.to_thread(self.pending)
        except (OSError, subprocess.SubprocessError):
            logger.exception("Could not check package updates")
            return f'<span foreground="{colors["bright"]["black"]}">󰏔  —</span>'
        if count == 0:
            return f'<span foreground="{colors["bright"]["black"]}">󰏔  0</span>'
        if oldest < self.wait_hours:
            # Clock: the oldest upgrade is still under a week old, so wait.
            color, advice = colors["normal"]["yellow"], ""
        else:
            # Download arrow: the oldest upgrade has waited long enough to install.
            color, advice = colors["normal"]["red"], ""
        return f'<span foreground="{color}">󰏔  {count}  {advice}</span>'

    def open(self):
        subprocess.Popen([terminal, "-e", "/usr/bin/yay"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Compositor(BackgroundPoll):
    """Show whether picom is running. Click to switch it on or off."""

    def __init__(self):
        super().__init__(name="compositor", font="SauceCodePro Nerd Font", fontsize=15,
                         padding=6, markup=True, update_interval=5)
        self.add_callbacks({"Button1": self.toggle})

    @staticmethod
    def running():
        return any(p.info["name"] == "picom" for p in psutil.process_iter(["name"]))

    async def apoll(self):
        on = await asyncio.to_thread(self.running)
        color = colors["normal"]["blue"] if on else colors["bright"]["black"]
        return f'<span foreground="{color}">\uf042</span>'

    def toggle(self):
        if self.running():
            subprocess.run(["pkill", "-x", "picom"])
        else:
            subprocess.Popen(["picom"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.timeout_add(0.5, self.force_update)


class NightLight(BackgroundPoll):
    """Warm the screen colour from evening to morning. Click to switch it off or back on.
    Right click keeps the warm colour on, even during the day."""

    day, night = 6500, 4500  # colour temperature in kelvin
    start, end, ramp = 20 * 60, 7 * 60, 60  # minutes after midnight, and minutes to fade

    def __init__(self):
        super().__init__(name="night_light", font="SauceCodePro Nerd Font", fontsize=15,
                         padding=6, markup=True, update_interval=60)
        self.enabled = True
        self.forced = False
        self.applied = None
        self.add_callbacks({"Button1": self.toggle, "Button3": self.force})

    def target(self, now=None):
        now = now or time.localtime()
        since = (now.tm_hour * 60 + now.tm_min - self.start) % 1440
        length = (self.end - self.start) % 1440
        if not self.enabled:
            return self.day
        if self.forced:
            return self.night
        if since >= length:
            return self.day
        warm = min(1, since / self.ramp, (length - since) / self.ramp)
        return round((self.day - (self.day - self.night) * warm) / 100) * 100

    process = None

    def apply(self, temperature):
        quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not WAYLAND:
            command = ["redshift", "-x"] if temperature == self.day else ["redshift", "-P", "-O", str(temperature)]
            subprocess.run(command, **quiet)
            return
        # On Wayland the colour lasts only while the program that set it keeps running.
        if self.process:
            self.process.terminate()
            self.process.wait()
            self.process = None
        if temperature != self.day:
            self.process = subprocess.Popen(["gammastep", "-O", str(temperature)], **quiet)

    def finalize(self):
        if self.process:
            self.process.terminate()
            self.process = None
        super().finalize()

    async def apoll(self):
        temperature = self.target()
        # On X11 repeat a warm setting every minute, because a monitor change resets it.
        if temperature != self.applied or (temperature != self.day and not WAYLAND):
            await asyncio.to_thread(self.apply, temperature)
            self.applied = temperature
        if not self.enabled:
            color = colors["bright"]["black"]
        else:
            color = colors["normal"]["blue" if temperature == self.day else "yellow"]
        return f'<span foreground="{color}">\uf186</span>'

    def toggle(self):
        self.enabled = not self.enabled
        if not self.enabled:
            self.forced = False
        self.force_update()

    def force(self):
        # Right click holds the night colour until the next right click or a left click off.
        self.forced = not self.forced
        if self.forced:
            self.enabled = True
        self.force_update()


class IdleLock(BackgroundPoll):
    """Lock the screen after a quiet spell. Click to keep the machine awake instead.

    A closed eye lets the power manager turn the screen off first, then locks, and then
    the power manager suspends. An open eye stops all of that. Playing audio, a microphone in use and a
    fullscreen window hold it off in the same way while they last.
    """

    minutes = 30  # after the screen turns off at 15, before the suspend at 45
    # The open eye lasts until logout. It survives a config reload.
    awake_flag = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "qtile-awake"
    presentation = ["xfconf-query", "-c", "xfce4-power-manager",
                    "-p", "/xfce4-power-manager/presentation-mode"]

    def __init__(self):
        super().__init__(name="idle_lock", font="SauceCodePro Nerd Font", fontsize=15,
                         padding=6, markup=True, update_interval=30)
        self.enabled = not self.awake_flag.exists()
        self.locked = False
        self.presenting = None
        self.add_callbacks({"Button1": self.toggle})

    # Wayland has no power manager here, so the widget also runs the other steps.
    screen_off_minutes, suspend_minutes = 15, 45
    idle_start = None  # Wayland: set by the idle timer one minute into a quiet spell
    screen_off = suspended = False

    @classmethod
    def went_idle(cls):
        cls.idle_start = time.monotonic() - 60

    @classmethod
    def woke(cls):
        cls.idle_start = None
        idle = qtile.widgets_map.get("idle_lock")
        if idle and idle.screen_off:
            idle.outputs("--on")
        if idle:
            idle.screen_off = idle.suspended = False

    @staticmethod
    def outputs(switch):
        subprocess.Popen(["wlopm", switch, "*"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def idle_seconds(self):
        if WAYLAND:
            return time.monotonic() - self.idle_start if self.idle_start else 0
        conn = self.qtile.core.conn
        info = conn.conn(xcffib.screensaver.key).QueryInfo(conn.default_screen.root.wid).reply()
        return info.ms_since_user_input / 1000

    def fullscreen(self):
        return any(s.group and s.group.current_window and s.group.current_window.fullscreen
                   for s in self.qtile.screens)

    @staticmethod
    def in_use():
        listeners, _, playing = audio_activity()
        return bool(listeners or playing)

    def present(self, on):
        """Presentation mode stops the power manager from blanking the screen and sleeping."""
        if on != self.presenting and not WAYLAND and not TESTING:
            subprocess.run(self.presentation + ["-n", "-t", "bool", "-s", str(on).lower()],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.presenting = on

    async def apoll(self):
        busy = self.fullscreen() or await asyncio.to_thread(self.in_use)
        # Wayland apps ask the compositor directly to stay awake, for example during video.
        busy = busy or (WAYLAND and self.qtile.core.inhibited)
        await asyncio.to_thread(self.present, busy or not self.enabled)
        idle = self.idle_seconds()
        if idle < self.minutes * 60:
            self.locked = False
        elif self.enabled and not self.locked and not busy:
            self.locked = True
            self.lock()
        if WAYLAND and self.enabled and not busy and not TESTING:
            if idle >= self.screen_off_minutes * 60 and not self.screen_off:
                self.screen_off = True
                self.outputs("--off")
            if idle >= self.suspend_minutes * 60 and not self.suspended:
                self.suspended = True
                self.lock()
                subprocess.Popen(["systemctl", "suspend"])
        if self.enabled:
            return f'<span foreground="{colors["normal"]["blue"]}">\uf070</span>'
        return f'<span foreground="{colors["normal"]["yellow"]}">\uf06e</span>'

    @staticmethod
    def lock():
        if not TESTING:
            subprocess.Popen([scripts_path + "lock.sh"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def toggle(self):
        self.enabled = not self.enabled
        if self.enabled:
            self.awake_flag.unlink(missing_ok=True)
        else:
            self.awake_flag.touch()
        self.force_update()


if WAYLAND:
    idle_timers = [IdleTimer(60, action=IdleLock.went_idle, resume=IdleLock.woke,
                             respect_inhibitor=False)]


def bar_menu(action):
    return {"Button1": lazy.spawn(["/usr/bin/python", scripts_path + "bar-menu.py", action])}


def init_widgets(right=True):
    base_widgets = [
        ActivityGroups(colors["normal"],
            fontsize=16,
            disable_drag=True,
            highlight_method="text",
            urgent_alert_method="text",
            this_current_screen_border=colors["normal"]["red"],
            active=colors["normal"]["blue"],
            inactive=colors["bright"]["black"],
            urgent_text=colors["normal"]["yellow"]
        ),
        widget.Sep(linewidth=1, padding=15),
        widget.CurrentLayout(font="Noto Sans Bold"),
        widget.Sep(linewidth=1, padding=15),
        widget.WindowName(font="Noto Sans"),
        widget.Sep(linewidth=1, padding=15),
        widget.TextBox(
            text=" ",
            mouse_callbacks=bar_menu("calendar"),
            padding=0,
            fontsize=16,
            foreground=colors["normal"]["blue"]
        ),
        widget.Clock(
            font="Noto Sans",
            mouse_callbacks=bar_menu("calendar"),
            format="%Y-%m-%d %H:%M",
        ),
        widget.Sep(linewidth=1, padding=15),
    ]

    all_widgets = base_widgets + [
        ScreenCapture(),
        AudioDevice("sink", "\uf028"),
        widget.Sep(linewidth=1, padding=15),
        AudioDevice("source", "\uf130"),
        widget.Sep(linewidth=1, padding=15),
        WaylandLanguage() if WAYLAND else Language(),
        NordLayer(),
        # Picom and the old-style tray exist only on X11.
        *([] if WAYLAND else [Compositor()]),
        NightLight(),
        IdleLock(),
        # The update count is only on the X11 bar.
        *([] if WAYLAND else [widget.Sep(linewidth=1, padding=15), Updates(),
                              widget.Sep(linewidth=1, padding=15)]),
        widget.StatusNotifier() if WAYLAND else widget.Systray(),
        widget.Sep(linewidth=1, padding=15),
        widget.TextBox(name="power", text="⏻", padding=5, fontsize=16,
                       mouse_callbacks=bar_menu("power"), foreground=colors["normal"]["red"]),
        widget.Sep(linewidth=0, padding=10),
    ]
    if right:
        return all_widgets
    else:
        return base_widgets

def wallpapers():
    """On Wayland Qtile draws the wallpapers that nitrogen sets on X11."""
    if not WAYLAND:
        return [{}, {}]
    try:
        saved = (Path.home() / ".config/nitrogen/bg-saved.cfg").read_text()
    except OSError:
        saved = ""
    files = dict(re.findall(r"\[xin_(\d)\]\s*file=(.+)", saved))
    return [{"wallpaper": files[n], "wallpaper_mode": "fill"} if n in files else {} for n in "01"]


screens = [
    # margin=[top,right,bottom,left]
    Screen(top=bar.Bar(widgets=init_widgets(), size=26, opacity=0.8, margin=[3,8,3,5]),
           **wallpapers()[0]),
    Screen(top=bar.Bar(widgets=init_widgets(right=False), size=26, opacity=0.8, margin=[3,8,3,5]),
           **wallpapers()[1]),
]

# Drag floating layouts.
mouse = [
    Drag([mod], "Button1", lazy.window.set_position_floating(), start=lazy.window.get_position()),
    Drag([mod], "Button3", lazy.window.set_size_floating(), start=lazy.window.get_size()),
    Click([mod], "Button2", lazy.window.bring_to_front()),
]

def is_mixer(win):
    # X11 reports class "pavucontrol". Wayland reports app id "org.pulseaudio.pavucontrol".
    return any("pavucontrol" in (name or "").lower() for name in (win.get_wm_class() or ()))


@hook.subscribe.client_new
def float_audio_mixer(client):
    # Float before the window is added to the group, so the tiled layout never
    # makes room for it. client_managed runs after that layout pass.
    sink = qtile.widgets_map.get("audio_sink")
    if sink and is_mixer(client) and time.monotonic() < sink.mixer_until:
        client.floating = True


@hook.subscribe.client_managed
def place_audio_mixer(client):
    sink = qtile.widgets_map.get("audio_sink")
    if sink and is_mixer(client) and time.monotonic() < sink.mixer_until:
        sink.position_mixer(client)


@hook.subscribe.float_change
def refresh_fullscreen_markers():
    for screen in qtile.screens:
        if screen.top and screen.top.qtile:
            screen.top.draw()


@hook.subscribe.shutdown
def restore_fallbacks():
    sink = qtile.widgets_map.get("audio_sink")
    if sink and sink.headphones.state and not TESTING:
        sink.headphones.release({d["name"]: d for d in items("sinks")})


# Apps to open at login. A menu asks which profile to start. Escape opens nothing.
work_terminal = [terminal, "--class", "work-session,Alacritty", "--working-directory",
                 os.path.expanduser(WORK_DIR), "-e", "zsh", "-ic", "claude --resume; exec zsh"]
profiles = {
    "Private": [["zen-browser"], ["Telegram"], ["steam"]],
    "Work": [["zen-browser"], ["Telegram"], ["discord"], ["slack"]] +
            ([work_terminal] if WORK_DIR else []),
}
fresh_login = False


def pick_profile():
    names = list(profiles)
    result = subprocess.run(["rofi", "-dmenu", "-i", "-no-custom", "-format", "i",
                             "-p", "Start", "-lines", str(len(names))],
                            input="\n".join(names), text=True, capture_output=True)
    index = result.stdout.strip()
    return names[int(index)] if result.returncode == 0 and index.isdecimal() else None


async def start_profile():
    name = await asyncio.to_thread(pick_profile)
    for command in profiles.get(name, []):
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            logger.exception("Could not start %s", command[0])


@hook.subscribe.startup_once
def startup_once():
    global fresh_login
    if TESTING:
        return
    fresh_login = True
    subprocess.call([scripts_path + "autostart.sh", SESSION])

@hook.subscribe.startup_complete
def startup_complete():
    if TESTING:
        return
    if WAYLAND:
        # This hook runs before the Wayland event loop starts. Waiting here for
        # wlr-randr would freeze Qtile, because only the loop can answer it.
        subprocess.Popen([scripts_path + "xrandr_setup.sh", "-m", SESSION])
    else:
        subprocess.call([scripts_path + "xrandr_setup.sh", "-m", SESSION])
    if fresh_login:
        create_task(start_profile())

# @hook.subscribe.startup
# def start_always():
#     Set the cursor to something sane in X
#     subprocess.Popen(["xsetroot", "-cursor_name", "left_ptr"])

@hook.subscribe.client_new
def client_new(client):
    # Native Wayland windows report an app id where X11 windows report a class.
    homes = {"zen": "1", "zen-browser": "1", "emacs": "2", "work-session": "4", "steam": "6",
             "slack": "8", "Slack": "8", "discord": "9", "Telegram": "0",
             "org.telegram.desktop": "0"}
    for name in client.get_wm_class() or ():
        if name in homes:
            client.togroup(homes[name])
            break

dgroups_key_binder = None
dgroups_app_rules = []  # type: list
follow_mouse_focus = True
bring_front_click = False
floats_kept_above = True
cursor_warp = False

floating_layout = layout.Floating(
    float_rules=[
        # Run the utility of `xprop` to see the wm class and name of an X client.
        *layout.Floating.default_float_rules,
        Match(title="branchdialog"),  # gitk
        Match(title="pinentry"),  # GPG key password entry
        Match(wm_class="confirmreset"),  # gitk
        Match(wm_class="makebranch"),  # gitk
        Match(wm_class="maketag"),  # gitk
        Match(wm_class="ssh-askpass"),  # ssh-askpass
        Match(wm_class="confirm"),
        Match(wm_class="dialog"),
        Match(wm_class="download"),
        Match(wm_class="error"),
        Match(wm_class="file_progress"),
        Match(wm_class="notification"),
        Match(wm_class="splash"),
        Match(wm_class="toolbar"),
        Match(wm_class="Arandr"),
        Match(wm_class="feh"),
        Match(wm_class="shutter"),
        Match(wm_type="_KDE_NET_WM_WINDOW_TYPE_OVERRIDE"),
        Match(wm_class="xfce4-clipman-history"),
        # Qtile Match uses re.match, so the pattern has to cover the Wayland app id
        # org.pulseaudio.pavucontrol as well as the X11 class pavucontrol.
        Match(wm_class=re.compile(r".*pavucontrol", re.IGNORECASE)),
        Match(wm_class="steam", title=re.compile(r"^(?!Steam$).+")),  # every Steam window but the main one
        Match(wm_class=re.compile(r"^(TelegramDesktop|org\.telegram\.desktop)$"), title="Media viewer"),
        Match(title=re.compile(r"^Picture.in.[Pp]icture$")),
    ],
    border_width=0,
)
auto_fullscreen = True
focus_on_window_activation = "smart"
reconfigure_screens = True

# If things like steam games want to auto-minimize themselves when losing
# focus, should we respect this or not?
auto_minimize = True

# When using the Wayland backend, this can be used to configure input devices.
wl_input_rules = None

# XXX: Gasp! We're lying here. In fact, nobody really uses or cares about this
# string besides java UI toolkits; you can see several discussions on the
# mailing lists, GitHub issues, and other WM documentation that suggest setting
# this string if your java app doesn't work correctly. We may as well just lie
# and say that we're a working one by default.
#
# We choose LG3D to maximize irony: it is a 3D non-reparenting WM written in
# java that happens to be on java's whitelist.
wmname = "LG3D"
