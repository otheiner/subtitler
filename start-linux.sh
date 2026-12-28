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
  # Not simply the newest: 3.15 is not supported yet, and 3.14 not on Intel Macs.
  python=python3
  for version in 3.13 3.12 3.11 3.10 3.14; do
    if "python$version" -c "import ensurepip" 2>/dev/null; then
      python="python$version"
      break
    fi
  done
  "$python" -m venv --clear .venv && .venv/bin/python -m pip install --quiet -e . ||
    fail "Setup failed. You need Python 3.10 to 3.14. See the installation steps in README.md."
fi
command -v ffmpeg >/dev/null || echo "FFmpeg is missing. See the installation steps in README.md."

exec .venv/bin/subtitler
