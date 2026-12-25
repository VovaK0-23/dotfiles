#!/bin/sh
# Monitor layouts. The second argument is the session: x11 (default) or wayland.

if [ "$2" = wayland ]; then
  # Output names differ from X11, so find the HDMI screen and the other one by name.
  outputs=$(wlr-randr | grep -v '^ ' | cut -d' ' -f1)
  main=$(echo "$outputs" | grep -m1 HDMI)
  other=$(echo "$outputs" | grep -v HDMI | head -n1)
  [ -n "$main" ] || exit 0
  case "$1" in
    -h) [ -n "$other" ] && wlr-randr --output "$other" --on --pos 0,0 --transform normal \
          --output "$main" --on --pos 2560,0 ;;
    -v) [ -n "$other" ] && wlr-randr --output "$other" --on --pos 0,0 --transform 90 \
          --output "$main" --on --pos 1080,0 ;;
    -m) for name in $(echo "$outputs" | grep -v HDMI); do wlr-randr --output "$name" --off; done
        wlr-randr --output "$main" --on --pos 0,0 ;;
  esac
  exit 0
fi

if [ "$1" = '-h' ]
then
  echo "horizontal"
  xrandr \
    --output DP-4 --mode 2560x1440 --pos 0x0 --rotate normal \
    --output DP-1 --off --output DP-2 --off --output DP-3 --off \
    --output HDMI-0 --primary --mode 1920x1080 --pos 2560x0 --rotate normal \
    --output DP-0 --off --output DP-5 --off

  nitrogen --restore &> /dev/null
elif [ "$1" = '-v' ]
then
  echo "vertical"
  xrandr \
    --output HDMI-0 --primary --mode 1920x1080 --pos 1080x0 --rotate normal \
    --output DP-2 --mode 1920x1080 --pos 0x0 --rotate left \

  feh --bg-fill \
    /usr/share/backgrounds/xfce/xfce-leaves.svg \
    Pictures/dark_vertical_anime_girls.jpg
elif [ "$1" = '-m' ]
then
  echo "vertical"
  xrandr \
    --output DP-0 --off --output DP-1 --off --output DP-2 --off --output DP-3 --off \
    --output HDMI-0 --mode 1920x1080 --pos 0x0 --rotate normal \
    --output DP-4 --off --output DP-5 --off

  nitrogen --restore &> /dev/null
else
  echo \
    " \
    -v set second monitor verticaly \
    -h set second monitor horizontaly \
    -m mono screen setup \
    "
  nitrogen --restore &> /dev/null
fi

