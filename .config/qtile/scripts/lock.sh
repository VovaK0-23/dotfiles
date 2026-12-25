#!/bin/sh
# Lock the screen in either session.
if [ -n "$HYPRLAND_INSTANCE_SIGNATURE" ]; then
  pgrep -x hyprlock > /dev/null || hyprlock
elif [ -n "$WAYLAND_DISPLAY" ]; then
  pgrep -x swaylock > /dev/null || swaylock -f -c 1d1f21
else
  light-locker-command --lock
fi
