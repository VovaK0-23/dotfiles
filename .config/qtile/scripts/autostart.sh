#!/bin/sh
# Started once at login. The first argument is the session: x11 or wayland.

/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1 &
/usr/bin/kdeconnectd &
solaar -w hide -b symbolic &
emacs --daemon &
dunst &
blueman-applet &
udiskie --smart-tray &
playerctld daemon

if [ "$1" = wayland ]; then
  # Qtile itself handles layouts, idle, locking and compositing here.
  wl-paste --watch cliphist store &
else
  setxkbmap -layout us,ru,ua  -option 'grp:rctrl_rshift_toggle'
  picom &
  xfce4-power-manager &
  light-locker &
  xfce4-clipman &
fi

sudo timeshift --check
