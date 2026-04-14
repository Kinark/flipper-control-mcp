#!/usr/bin/env python3
"""
Flipper Zero MCP Server

Exposes Flipper Zero device control as MCP tools for AI models.
Supports button input, screen capture, system commands, app control, and GPIO.
"""

import sys
import os
import time
import serial
from contextlib import contextmanager
from typing import Optional

from mcp.server.fastmcp import FastMCP

# Add project root to path so imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flipperzero_protobuf_py.flipper_protobuf import ProtoFlipper
from flipperzero_protobuf_py.flipperzero_protobuf_compiled import flipper_pb2, system_pb2
from src.helpers import flipper_serial_by_name, print_screen_braille3, print_screen_compact

# ---------------------------------------------------------------------------
# Extended ProtoFlipper with reboot commands
# ---------------------------------------------------------------------------

class ProtoFlipperExt(ProtoFlipper):
    def cmd_reboot_os(self):
        cmd_data = system_pb2.RebootRequest()
        cmd_data.mode = system_pb2.RebootRequest.RebootMode.OS
        return self._cmd_send_and_read_answer(cmd_data, 'system_reboot_request')

    def cmd_reboot_dfu(self):
        cmd_data = system_pb2.RebootRequest()
        cmd_data.mode = system_pb2.RebootRequest.RebootMode.DFU
        return self._cmd_send_and_read_answer(cmd_data, 'system_reboot_request')

    def cmd_reboot_update(self):
        cmd_data = system_pb2.RebootRequest()
        cmd_data.mode = system_pb2.RebootRequest.RebootMode.UPDATE
        return self._cmd_send_and_read_answer(cmd_data, 'system_reboot_request')


# ---------------------------------------------------------------------------
# Connection manager
# ---------------------------------------------------------------------------

_connection: Optional[dict] = None


def _connect(flipper_name: str) -> dict:
    """Open serial + start RPC session. Returns {"serial": ..., "proto": ...}."""
    global _connection

    # Reuse if already connected to the same device
    if _connection and _connection.get("name") == flipper_name:
        try:
            _connection["proto"].cmd_system_ping()
            return _connection
        except Exception:
            _disconnect()

    flp_serial = flipper_serial_by_name(flipper_name)
    if not flp_serial:
        raise RuntimeError(
            f"Flipper '{flipper_name}' not found. "
            "Pass the device name (e.g. 'Uwu69') or full serial path."
        )

    ser = serial.Serial(flp_serial, timeout=1)
    ser.baudrate = 230400
    ser.flushOutput()
    ser.flushInput()
    ser.timeout = None
    ser.read_until(b'>: ')
    ser.write(b"start_rpc_session\r")
    ser.read_until(b'\n')

    proto = ProtoFlipperExt(ser)
    _connection = {"serial": ser, "proto": proto, "name": flipper_name}
    return _connection


def _disconnect():
    global _connection
    if _connection:
        try:
            _connection["proto"].cmd_flipper_stop_session()
        except Exception:
            pass
        try:
            _connection["serial"].close()
        except Exception:
            pass
        _connection = None


def _get_proto(flipper_name: str) -> ProtoFlipperExt:
    return _connect(flipper_name)["proto"]


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "Flipper Zero",
    instructions=(
        "Control a Flipper Zero device over USB serial. "
        "You MUST call `connect` first with the device name or serial port path. "
        "Then use the other tools to interact: press buttons, take screenshots, "
        "launch apps, control GPIO pins, etc. "
        "Use `screenshot` frequently to see what's on screen after pressing buttons."
    ),
)


# -- Connection -------------------------------------------------------------

@mcp.tool()
def connect(flipper_name: str) -> str:
    """Connect to a Flipper Zero device.

    Args:
        flipper_name: Device name (e.g. 'Uwu69') or full serial port path
                      (e.g. '/dev/cu.usbmodemflip_Uwu691').
    """
    _connect(flipper_name)
    return f"Connected to Flipper '{flipper_name}'."


@mcp.tool()
def disconnect() -> str:
    """Disconnect from the currently connected Flipper Zero."""
    _disconnect()
    return "Disconnected."


# -- System -----------------------------------------------------------------

@mcp.tool()
def ping(flipper_name: str) -> str:
    """Ping the Flipper Zero to check connectivity.

    Args:
        flipper_name: Device name or serial port path.
    """
    proto = _get_proto(flipper_name)
    result = proto.cmd_system_ping()
    if result == b'\xde\xad\xbe\xef':
        return "pong - Flipper is alive!"
    return f"Unexpected ping response: {result.hex()}"


@mcp.tool()
def alert(flipper_name: str) -> str:
    """Play an audiovisual alert on the Flipper (LED + buzzer).

    Args:
        flipper_name: Device name or serial port path.
    """
    proto = _get_proto(flipper_name)
    proto.cmd_system_audiovisual_alert()
    return "Alert played."


@mcp.tool()
def reboot(flipper_name: str, mode: str = "os") -> str:
    """Reboot the Flipper Zero.

    Args:
        flipper_name: Device name or serial port path.
        mode: Reboot mode - 'os' (normal), 'dfu' (firmware flash), or 'update'.
    """
    proto = _get_proto(flipper_name)
    mode = mode.lower()
    if mode == "os":
        proto.cmd_reboot_os()
    elif mode == "dfu":
        proto.cmd_reboot_dfu()
    elif mode == "update":
        proto.cmd_reboot_update()
    else:
        return f"Unknown reboot mode '{mode}'. Use 'os', 'dfu', or 'update'."
    _disconnect()
    return f"Rebooting Flipper in '{mode}' mode. Connection closed."


# -- Input / Navigation -----------------------------------------------------

@mcp.tool()
def press_button(flipper_name: str, button: str, press_type: str = "short") -> str:
    """Press a button on the Flipper Zero.

    Use this to navigate the Flipper's UI menus and interact with apps.

    Args:
        flipper_name: Device name or serial port path.
        button: Button to press - 'up', 'down', 'left', 'right', 'ok', or 'back'.
        press_type: 'short' (default) or 'long'.
    """
    proto = _get_proto(flipper_name)
    button = button.upper()
    press_type = press_type.upper()

    valid_buttons = {"UP", "DOWN", "LEFT", "RIGHT", "OK", "BACK"}
    valid_types = {"SHORT", "LONG"}

    if button not in valid_buttons:
        return f"Invalid button '{button}'. Use one of: {', '.join(sorted(valid_buttons))}"
    if press_type not in valid_types:
        return f"Invalid press type '{press_type}'. Use 'short' or 'long'."

    proto.cmd_gui_send_input(f"{press_type} {button}")
    return f"Pressed {press_type} {button}."


@mcp.tool()
def press_buttons(flipper_name: str, sequence: str) -> str:
    """Press a sequence of buttons with small delays between them.

    Useful for navigating multiple menu levels at once.

    Args:
        flipper_name: Device name or serial port path.
        sequence: Comma-separated button names, e.g. 'down,down,ok,right,ok'.
                  Each can optionally have a type prefix: 'long:ok', 'short:down'.
    """
    proto = _get_proto(flipper_name)
    results = []

    for item in sequence.split(","):
        item = item.strip()
        if ":" in item:
            press_type, button = item.split(":", 1)
        else:
            press_type, button = "SHORT", item

        button = button.upper()
        press_type = press_type.upper()

        valid_buttons = {"UP", "DOWN", "LEFT", "RIGHT", "OK", "BACK"}
        if button not in valid_buttons:
            results.append(f"Skipped invalid button '{button}'")
            continue

        proto.cmd_gui_send_input(f"{press_type} {button}")
        results.append(f"{press_type} {button}")
        time.sleep(0.15)

    return "Pressed: " + " -> ".join(results)


# -- Screen -----------------------------------------------------------------

@mcp.tool()
def screenshot(flipper_name: str, style: str = "braille") -> str:
    """Capture the current Flipper Zero screen as text art.

    Call this after pressing buttons to see the result on screen.

    Args:
        flipper_name: Device name or serial port path.
        style: Rendering style - 'braille' (detailed, default) or 'compact' (small).
    """
    proto = _get_proto(flipper_name)
    screen_data = proto.cmd_gui_snapshot_screen()

    if style == "compact":
        return print_screen_compact(screen_data, return_output=True)
    else:
        return print_screen_braille3(screen_data, return_output=True)


# -- App Control ------------------------------------------------------------

@mcp.tool()
def app_start(flipper_name: str, app_name: str, args: str = "") -> str:
    """Start an application on the Flipper Zero.

    Args:
        flipper_name: Device name or serial port path.
        app_name: Application name/path (e.g. 'NFC', 'SubGHz', 'GPIO').
        args: Optional arguments to pass to the app.
    """
    proto = _get_proto(flipper_name)
    proto.cmd_app_start(app_name, args)
    return f"Started app '{app_name}'" + (f" with args '{args}'" if args else ".")


@mcp.tool()
def app_exit(flipper_name: str) -> str:
    """Exit/close the currently running app on the Flipper.

    Args:
        flipper_name: Device name or serial port path.
    """
    proto = _get_proto(flipper_name)
    proto.cmd_app_exit()
    return "App exit sent."


@mcp.tool()
def app_load_file(flipper_name: str, path: str) -> str:
    """Load a file into the current running app.

    Args:
        flipper_name: Device name or serial port path.
        path: Path on the Flipper's filesystem (e.g. '/ext/nfc/MyCard.nfc').
    """
    proto = _get_proto(flipper_name)
    proto.cmd_app_load_file(path)
    return f"Loaded file '{path}' into app."


@mcp.tool()
def app_button_press(flipper_name: str, args: str) -> str:
    """Send a virtual button press to the running app.

    Args:
        flipper_name: Device name or serial port path.
        args: Button arguments (app-specific).
    """
    proto = _get_proto(flipper_name)
    proto.cmd_app_button_press(args)
    return f"App button press sent with args '{args}'."


@mcp.tool()
def app_button_release(flipper_name: str) -> str:
    """Release a virtual button in the running app.

    Args:
        flipper_name: Device name or serial port path.
    """
    proto = _get_proto(flipper_name)
    proto.cmd_app_button_release()
    return "App button released."


# -- GPIO -------------------------------------------------------------------

@mcp.tool()
def gpio_set_mode(flipper_name: str, pin: int, mode: str) -> str:
    """Set a GPIO pin mode on the Flipper Zero.

    Args:
        flipper_name: Device name or serial port path.
        pin: Pin number (0=PC0, 1=PC1, 2=PC3, 3=PB2, 4=PB3, 5=PA4, 6=PA6, 7=PA7).
        mode: Pin mode - 'output' or 'input'.
    """
    proto = _get_proto(flipper_name)
    mode_val = 0 if mode.lower() == "output" else 1
    proto.cmd_gpio_set_pin_mode(pin, mode_val)
    return f"GPIO pin {pin} set to {mode.upper()} mode."


@mcp.tool()
def gpio_write(flipper_name: str, pin: int, value: int) -> str:
    """Write a value to a GPIO pin (must be in output mode).

    Args:
        flipper_name: Device name or serial port path.
        pin: Pin number (0-7).
        value: 0 (LOW) or 1 (HIGH).
    """
    proto = _get_proto(flipper_name)
    proto.cmd_gpio_write_pin(pin, value)
    return f"GPIO pin {pin} set to {'HIGH' if value else 'LOW'}."


@mcp.tool()
def gpio_read(flipper_name: str, pin: int) -> str:
    """Read the value of a GPIO pin (must be in input mode).

    Args:
        flipper_name: Device name or serial port path.
        pin: Pin number (0-7).
    """
    proto = _get_proto(flipper_name)
    result = proto.cmd_gpio_read_pin(pin)
    return f"GPIO pin {pin} value: {result}"


@mcp.tool()
def gpio_set_pull(flipper_name: str, pin: int, pull: str) -> str:
    """Configure pull-up/pull-down resistor on a GPIO input pin.

    Args:
        flipper_name: Device name or serial port path.
        pin: Pin number (0-7).
        pull: Pull mode - 'no', 'up', or 'down'.
    """
    proto = _get_proto(flipper_name)
    pull_map = {"no": 0, "up": 1, "down": 2}
    pull_val = pull_map.get(pull.lower(), 0)
    proto.cmd_gpio_set_input_pull(pin, pull_val)
    return f"GPIO pin {pin} pull set to {pull.upper()}."


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    mcp.run()

if __name__ == "__main__":
    main()
