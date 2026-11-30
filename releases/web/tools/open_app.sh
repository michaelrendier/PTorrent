#!/bin/sh
# Open the PTorrent web app in your browser with the current session token (the token is read from the file and handed to the browser; it is not printed).
#   tools/open_app.sh [URL] [TOKEN_FILE]
# Defaults: the Apache address http://localhost/PTorrent/ and ~/.config/ptorrent/ptorrentd.token (the systemd service). For a daemon started by hand use
#   tools/open_app.sh http://127.0.0.1:8801/ /path/to/its/--token-file
URL="${1:-http://localhost/PTorrent/}"
FILE="${2:-$HOME/.config/ptorrent/ptorrentd.token}"
[ -r "$FILE" ] || { echo "no token file at $FILE (start ptorrentd with --token-file, or paste the #token=... address it printed)" >&2; exit 1; }
exec xdg-open "$URL#token=$(cat "$FILE")"
