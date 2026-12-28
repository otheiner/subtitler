#!/usr/bin/env bash
# LINUX: opens Subtitler in your browser.
# Right-click this file and choose "Run as a Program", or run ./start-linux.sh in a terminal.
# Close the window that appears, or press Ctrl+C in it, to quit.
# (start-mac.command runs this file too, because the steps are the same.)
cd "$(dirname "$0")" || exit 1

fail() {
  echo "$1"
  [ -t 0 ] && read -r -p "Press Enter to close this window."
  exit 1
}

if ! .venv/bin/python -c "import subtitler" 2>/dev/null; then
  echo "Setting up Subtitler. This is only needed once and takes a few minutes..."
  python3 -m venv .venv && .venv/bin/python -m pip install --quiet -e . ||
    fail "Setup failed. See the installation steps in README.md."
fi
command -v ffmpeg >/dev/null || echo "FFmpeg is missing. See the installation steps in README.md."

exec .venv/bin/subtitler
