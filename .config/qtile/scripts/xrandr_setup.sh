#!/bin/sh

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

