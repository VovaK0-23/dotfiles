#!/usr/bin/python
"""Qtile calendar and session controls."""
import os
import time
from pathlib import Path
import subprocess
import sys

WAYLAND = bool(os.environ.get("WAYLAND_DISPLAY"))
HYPRLAND = bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))
LOCK = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "lock.sh")]
# Hyprland 0.57 only accepts the Lua dispatcher form.
LOGOUT = ["hyprctl", "dispatch", "hl.dsp.exit()"]


def qtile_client():
    # The qtile command spends about half a second starting Python. The socket is instant.
    from libqtile.command.client import InteractiveCommandClient
    return InteractiveCommandClient()


def calendar_anchor():
    """Right edge of the clock, and the first pixel row below the bar."""
    client = qtile_client()
    clock = client.widget["clock"].info()
    bar = client.bar["top"].info()
    screen = client.screen.info()
    right = bar["x"] + clock["offset"] + clock["width"]
    top = bar["fullsize"] if bar.get("position") == "top" else bar["y"] + bar["height"]
    return right, top, screen["x"], screen["width"]


def calendar_popup():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    right, top, screen_x, screen_width = calendar_anchor()
    window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL if WAYLAND else Gtk.WindowType.POPUP)
    window.set_decorated(False)
    window.set_border_width(10)
    calendar = Gtk.Calendar()
    calendar.set_property("show-week-numbers", True)
    window.add(calendar)

    if WAYLAND:
        # A native layer surface can sit under the clock. An XWayland popup cannot
        # read the real pointer, so it used to open wherever XWayland last saw it.
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import GtkLayerShell
        GtkLayerShell.init_for_window(window)
        GtkLayerShell.set_namespace(window, "qtile-calendar")
        GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(window, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(window, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_exclusive_zone(window, 0)
        GtkLayerShell.set_keyboard_mode(window, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        GtkLayerShell.set_margin(window, GtkLayerShell.Edge.TOP, top)
        GtkLayerShell.set_margin(window, GtkLayerShell.Edge.RIGHT,
                                 max(0, screen_x + screen_width - right))
        window.show_all()
        width, height = window.get_size()
    else:
        window.show_all()
        width, height = window.get_size()
        window.move(max(screen_x, right - width), top)

    calendar.grab_focus()

    def outside(_, event):
        if not (0 <= event.x < width and 0 <= event.y < height):
            Gtk.main_quit()

    window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    window.connect("button-press-event", outside)
    window.connect("key-press-event", lambda _, e: Gtk.main_quit() if e.keyval == Gdk.KEY_Escape else False)
    window.connect("destroy", lambda *_: Gtk.main_quit())
    if WAYLAND:
        window.connect("focus-out-event", lambda *_: Gtk.main_quit())
    grabbed = False
    if not WAYLAND:
        seat = Gdk.Display.get_default().get_default_seat()
        grabbed = seat.grab(window.get_window(), Gdk.SeatCapabilities.KEYBOARD | Gdk.SeatCapabilities.POINTER,
                            True, None, None, None, None) == Gdk.GrabStatus.SUCCESS
    else:
        # A click on another window should close this, even if focus-out is missed.
        from gi.repository import GLib
        client = qtile_client()
        focused = client.group.info().get("focus")
        opened = time.monotonic()

        def focus_moved():
            if time.monotonic() - opened > 0.5 and client.group.info().get("focus") != focused:
                Gtk.main_quit()
                return False
            return True

        GLib.timeout_add(200, focus_moved)
    Gtk.main()
    if grabbed:
        seat.ungrab()


def close_running_calendar():
    """A second click on the clock closes the open calendar. Returns True if one was closed."""
    closed = False
    for pid in os.listdir("/proc"):
        if not pid.isdecimal() or int(pid) == os.getpid():
            continue
        try:
            args = Path("/proc", pid, "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if len(args) > 2 and args[1].endswith(b"bar-menu.py") and args[2] == b"calendar":
            os.kill(int(pid), 15)
            closed = True
    return closed


def choose(prompt, options):
    icons = {"Lock": "\uf023", "Logout": "\uf08b", "Suspend": "\uf186", "Reboot": "\uf01e",
             "Shut down": "\uf011", "Cancel": "\uf00d"}
    labels = list(options)
    rows = [f'<span font_desc="SauceCodePro Nerd Font Mono 15">{icons[label]}</span>   {label}'
            for label in labels]
    result = subprocess.run(["rofi", "-dmenu", "-no-custom", "-markup-rows",
                             "-format", "i", "-p", prompt, "-lines", str(len(labels)),
                             "-selected-row", "0"],
                            input="\n".join(rows), text=True, capture_output=True)
    index = result.stdout.strip()
    if result.returncode == 0 and index.isdecimal() and int(index) < len(labels):
        return labels[int(index)]
    return ""


def power_menu():
    actions = {"Lock": LOCK,
               "Suspend": ["systemctl", "suspend"],
               "Reboot": ["systemctl", "reboot"],
               "Shut down": ["systemctl", "poweroff"]}
    if HYPRLAND:
        # Leave the compositor cleanly. A session kill makes start-hyprland abort.
        actions = {"Lock": LOCK, "Logout": LOGOUT,
                   "Suspend": ["systemctl", "suspend"],
                   "Reboot": ["systemctl", "reboot"],
                   "Shut down": ["systemctl", "poweroff"]}
    action = choose("Power", actions)
    if action not in actions:
        return
    if action in ("Reboot", "Shut down") and choose(action + "?", ["Cancel", action]) != action:
        return
    if WAYLAND and action == "Suspend":
        # On X11 light-locker locks before sleep by itself.
        subprocess.run(LOCK)
    result = subprocess.run(actions[action], capture_output=True)
    if result.returncode:
        subprocess.run(["notify-send", "Power menu", action + " failed."])


if __name__ == "__main__":
    if sys.argv[1] == "calendar":
        if not close_running_calendar():
            calendar_popup()
    elif sys.argv[1] == "power":
        power_menu()
