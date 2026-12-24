#!/bin/bash
#
# diagnose_clipboard.sh - Diagnoses why macOS Universal Clipboard is not working.
#
# Checks the Continuity daemons, the clipboard sharing preference, the
# useractivityd Group Container, the shared pasteboard files, the AWDL
# interface, and the last 15 minutes of Continuity log events. Prints a
# verdict naming the likely failure. Read-only; changes nothing.
#
# Usage:
#   diagnose_clipboard.sh [-h|--help] [-v|--version]
#
# Requirements: macOS, Bash 3.2 or later.

VERSION="1.0.0"

case "${1:-}" in
    -v|--version)
        echo "diagnose_clipboard.sh version $VERSION"
        exit 0
        ;;
    -h|--help)
        echo "Usage: diagnose_clipboard.sh [-h|--help] [-v|--version]"
        echo "  Diagnoses macOS Universal Clipboard problems. Read-only."
        echo "  -h, --help      Show this help message"
        echo "  -v, --version   Show the script version"
        exit 0
        ;;
    "")
        ;;
    *)
        echo "Unknown option: $1" >&2
        exit 2
        ;;
esac

echo "========================================================"
echo "    UNIVERSAL CLIPBOARD DIAGNOSTIC REPORT"
echo "========================================================"
echo "Run Date: $(date)"
echo ""

ERRORS_FOUND=0

# 1. Daemon Check
echo "[1/6] Inspecting required user daemons..."
DAEMONS=("pboard" "useractivityd" "sharingd")
for d in "${DAEMONS[@]}"; do
    PID=$(pgrep -x "$d")
    if [[ -n "$PID" ]]; then
        echo "  [OK] $d is running (PID: $PID)"
    else
        echo "  [FAIL] $d is NOT running."
        ERRORS_FOUND=$((ERRORS_FOUND + 1))
    fi
done

# 2. Preference Check
echo ""
echo "[2/6] Checking com.apple.coreservices.useractivityd preferences..."
SHARING_ENABLED=$(defaults read com.apple.coreservices.useractivityd ClipboardSharingEnabled 2>/dev/null)
if [[ "$SHARING_ENABLED" == "1" ]]; then
    echo "  [OK] ClipboardSharingEnabled is 1 (True)"
else
    echo "  [WARN] ClipboardSharingEnabled is not explicitly set to 1 (Value: '$SHARING_ENABLED')"
fi

# 3. Group Container Access & Ownership Check
echo ""
echo "[3/6] Inspecting Group Container permissions..."
CONTAINER_DIR="$HOME/Library/Group Containers/group.com.apple.coreservices.useractivityd"
if [[ -d "$CONTAINER_DIR" ]]; then
    OWNER=$(stat -f "%Su" "$CONTAINER_DIR")
    CURRENT_USER=$(id -un)
    if [[ "$OWNER" == "$CURRENT_USER" ]]; then
        echo "  [OK] Group Container owned by $CURRENT_USER"
    else
        echo "  [FAIL] Ownership mismatch: Group Container owned by '$OWNER', expected '$CURRENT_USER'"
        ERRORS_FOUND=$((ERRORS_FOUND + 1))
    fi
else
    echo "  [FAIL] Group Container path does not exist: $CONTAINER_DIR"
    ERRORS_FOUND=$((ERRORS_FOUND + 1))
fi

# 4. Shared Pasteboard Directory State
echo ""
echo "[4/6] Checking shared-pasteboard backing files..."
SHARED_DIR="$CONTAINER_DIR/shared-pasteboard"
if [[ -d "$SHARED_DIR" ]]; then
    # shellcheck disable=SC2012 # count of names in a system directory; names are not parsed
    BLOB_COUNT=$(ls -1 "$SHARED_DIR" 2>/dev/null | wc -l | tr -d ' ')
    echo "  [INFO] Found $BLOB_COUNT file(s) in shared-pasteboard:"
    # shellcheck disable=SC2012 # long listing is shown to the user as-is, not parsed
    ls -lT "$SHARED_DIR" 2>/dev/null | tail -n +2 | sed 's/^/         /'
else
    echo "  [WARN] shared-pasteboard subdirectory does not exist."
fi

# 5. Interface Link Check (AWDL & Bluetooth)
echo ""
echo "[5/6] Inspecting AWDL (Apple Wireless Direct Link)..."
if ifconfig awdl0 >/dev/null 2>&1; then
    AWDL_STATUS=$(ifconfig awdl0 | awk '/status:/ {print $2}')
    AWDL_FLAGS=$(ifconfig awdl0 | head -n 1 | awk '{print $2}')
    echo "  [OK] awdl0 exists (Flags: $AWDL_FLAGS, Status: ${AWDL_STATUS:-active})"
else
    echo "  [FAIL] awdl0 interface not detected."
    ERRORS_FOUND=$((ERRORS_FOUND + 1))
fi

# 6. Unified Log Telemetry Analysis (Recent 15 minutes)
echo ""
echo "[6/6] Scanning Unified Log telemetry for IDS / Continuity events..."

IDS_COMPANIONS=$(log show --predicate 'subsystem == "com.apple.sharing" AND composedMessage CONTAINS[c] "CompanionLink changed"' --last 15m --style compact 2>/dev/null | grep -c "CompanionLink")
# shellcheck disable=SC2126 # grep -v pipeline; wc -l counts the remaining lines
RP_EVENTS=$(log show --predicate 'subsystem CONTAINS "useractivityd" AND (composedMessage CONTAINS[c] "remotePasteboard" OR composedMessage CONTAINS[c] "pasteboard")' --last 15m --style compact 2>/dev/null | grep -v "^Filtering" | grep -v "^Timestamp" | wc -l | tr -d ' ')
# shellcheck disable=SC2126 # grep -v pipeline; wc -l counts the remaining lines
AUTH_ERRORS=$(log show --predicate 'subsystem CONTAINS "useractivityd" AND (composedMessage CONTAINS[c] "denied" OR composedMessage CONTAINS[c] "unauthorized" OR composedMessage CONTAINS[c] "IDS error")' --last 15m --style compact 2>/dev/null | grep -v "^Filtering" | grep -v "^Timestamp" | wc -l | tr -d ' ')

echo "  - Proximity / CompanionLink detections (last 15m): $IDS_COMPANIONS"
echo "  - Remote pasteboard log events (last 15m):         $RP_EVENTS"
echo "  - Continuity authorization/IDS errors (last 15m):  $AUTH_ERRORS"

# Summary & Plain-Text Root Cause Report
echo ""
echo "========================================================"
echo "                 DIAGNOSTIC VERDICT"
echo "========================================================"

if [[ "$ERRORS_FOUND" -gt 0 ]]; then
    echo "PRIMARY FAILURE: Local system / permissions degradation on macOS."
    echo "One or more core daemons or required directories are either missing,"
    echo "not running, or locked by permissions."
elif [[ "$IDS_COMPANIONS" -gt 0 && "$RP_EVENTS" -eq 0 ]]; then
    echo "PRIMARY FAILURE: IDS Continuity / Identity Token Deadlock."
    echo ""
    echo "Explanation:"
    echo "1. The transport layer (BLE / AWDL / CompanionLink) is operational."
    echo "   macOS successfully detects the companion device nearby."
    echo "2. However, useractivityd recorded zero remote pasteboard transactions."
    echo "3. This means either the remote device (iPhone) is not broadcasting"
    echo "   UAPasteboard advertisements, or the incoming advertisement is dropped"
    echo "   by the OS before reaching useractivityd due to an invalid/expired"
    echo "   cryptographic trust token between the hardware IDs."
elif [[ "$RP_EVENTS" -gt 0 && "$AUTH_ERRORS" -gt 0 ]]; then
    echo "PRIMARY FAILURE: End-to-End Encryption / Keychain Circle Mismatch."
    echo ""
    echo "Explanation:"
    echo "The Mac is receiving pasteboard advertisements, but payload decryption"
    echo "or remote authorization is failing at the security circle level."
else
    echo "PRIMARY FAILURE: Idle or Inconclusive Telemetry."
    echo ""
    echo "Explanation:"
    echo "No remote pasteboard requests or companion events were registered in the"
    echo "last 15 minutes. To get an active reading, copy text on the remote device"
    echo "and attempt to paste on the Mac immediately before running this script."
fi
echo "========================================================"