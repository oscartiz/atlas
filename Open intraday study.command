#!/bin/zsh
set -eu
cd -- "${0:A:h}"
/opt/homebrew/bin/python3 -B flow_service.py check
/usr/bin/open "$HOME/Library/Application Support/AtlasPaper/flow-state/Flow.html"
