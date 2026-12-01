#!/usr/bin/env bash
# Dev server for the game. The page is NOT reloaded when a file changes:
# the game is played in the browser and an automatic refresh in the middle
# of a run throws the session away. Reload by hand (F5) when you want it.
#
# --ignore='**' tells live-server to watch nothing, which is what turns off
# the auto refresh. Everything is still served.
live-server --port=8000 --no-browser --quiet --cors --ignore='**'
