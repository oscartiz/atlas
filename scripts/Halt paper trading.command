#!/bin/zsh
set -u
cd -- "${0:A:h}/.." || exit 1
if ! /opt/homebrew/bin/python3 -B core/emergency.py halt; then
    print -u2 'Initial stop check failed. Inspect the report immediately. Continuing with read-only checks.'
fi
print 'Waiting up to two minutes for stopped, flat accounts. Full replay may take longer.'
if /opt/homebrew/bin/python3 -B core/emergency.py wait; then
    print 'Both ledgers replayed. All 13 paper accounts are stopped and flat.'
    exit 0
fi
print -u2 'Exit unconfirmed. Keep the workers running for reductions. Inspect the report above.'
exit 2
