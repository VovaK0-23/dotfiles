#!/usr/bin/python
"""Qtile calendar and session controls."""
import subprocess
import sys


def calendar_popup():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.set_border_width(10)
    calendar = Gtk.Calendar()
    calendar.set_property("show-week-numbers", True)
    window.add(calendar)
    seat = Gdk.Display.get_default().get_default_seat()
    _, x, y = seat.get_pointer().get_position()
    monitor = Gdk.Display.get_default().get_monitor_at_point(x, y).get_geometry()
    window.show_all()
    width, height = window.get_size()
    window.move(max(monitor.x, min(x - width // 2, monitor.x + monitor.width - width)),
                monitor.y + 32)
    calendar.grab_focus()

    def outside(_, event):
        if not (0 <= event.x < width and 0 <= event.y < height):
            Gtk.main_quit()

    window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    window.connect("button-press-event", outside)
    window.connect("key-press-event", lambda _, e: Gtk.main_quit() if e.keyval == Gdk.KEY_Escape else False)
    window.connect("destroy", lambda *_: Gtk.main_quit())
    if seat.grab(window.get_window(), Gdk.SeatCapabilities.KEYBOARD | Gdk.SeatCapabilities.POINTER,
                 True, None, None, None, None) == Gdk.GrabStatus.SUCCESS:
        Gtk.main()
        seat.ungrab()


def choose(prompt, options):
    icons = {"Lock": "\uf023", "Suspend": "\uf186", "Reboot": "\uf01e",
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
    actions = {"Lock": ["light-locker-command", "--lock"],
               "Suspend": ["systemctl", "suspend"],
               "Reboot": ["systemctl", "reboot"],
               "Shut down": ["systemctl", "poweroff"]}
    action = choose("Power", actions)
    if action not in actions:
        return
    if action in ("Reboot", "Shut down") and choose(action + "?", ["Cancel", action]) != action:
        return
    result = subprocess.run(actions[action], capture_output=True)
    if result.returncode:
        subprocess.run(["notify-send", "Power menu", action + " failed."])


if __name__ == "__main__":
    if sys.argv[1] == "calendar":
        calendar_popup()
    elif sys.argv[1] == "power":
        power_menu()
