#!/bin/bash
# Force reset Flipper Zero via USB reset
# Use when the Flipper becomes unresponsive to CLI commands

echo "Attempting USB reset of Flipper Zero..."

python3 << 'EOF'
import usb.core

# Flipper Zero USB IDs (STMicroelectronics Virtual COM Port)
FLIPPER_VID = 0x0483
FLIPPER_PID = 0x5740

dev = usb.core.find(idVendor=FLIPPER_VID, idProduct=FLIPPER_PID)
if dev:
    print(f"Found: {dev.manufacturer} {dev.product} ({dev.serial_number})")
    dev.reset()
    print("USB reset sent successfully!")
else:
    print("Flipper not found. Is it connected?")
    exit(1)
EOF

sleep 2
echo "Verifying connection..."
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
timeout 3 python3 "$SCRIPT_DIR/../papaleguess-tools/flipperzero-cli-tools/rpc.py" Joker ping 2>/dev/null && echo "Flipper is responding!" || echo "Flipper still not responding - may need manual reboot (LEFT+BACK 5s)"
