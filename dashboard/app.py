"""A small, isolated Bluetooth pairing UI for a PlayStation 5 controller."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
import select
import time
from typing import Iterable

import streamlit as st
import streamlit.components.v1 as components

from controller_input import ControllerReader
from controller_vibration import ControllerVibration, VibrationError
from mode_switch import ps4_network_state, request_mode, request_ps4_network

SCAN_SECONDS = 8
MAC_PATTERN = re.compile(r"^(?:Device\s+)?(?P<mac>(?:[0-9A-F]{2}:){5}[0-9A-F]{2})\s*(?P<name>.*)$", re.I)
SETTINGS_FILE = Path.home() / ".config" / "ps5-controller-ui" / "controller.json"
PS4_INPUT_GATE = Path("/run/ps4-bridge/input-enabled")


def bluetoothctl(*args: str, timeout: int = 45) -> tuple[int, str]:
    """Run bluetoothctl without changing any project-specific Bluetooth service."""
    result = subprocess.run(
        ["bluetoothctl", *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, timeout=timeout, check=False,
    )
    return result.returncode, result.stdout.strip()


def parse_devices(lines: Iterable[str]) -> list[tuple[str, str]]:
    devices: dict[str, str] = {}
    for line in lines:
        match = MAC_PATTERN.match(line.strip())
        if match:
            mac = match.group("mac").upper()
            name = match.group("name").strip() or "Unknown device"
            devices[mac] = name
    return sorted(devices.items(), key=lambda item: item[1].lower())


def scan_devices() -> list[tuple[str, str]]:
    bluetoothctl("power", "on")
    bluetoothctl("pairable", "on")
    # `--timeout` guarantees that scanning stops even if the browser is closed.
    bluetoothctl("--timeout", str(SCAN_SECONDS), "scan", "on", timeout=SCAN_SECONDS + 5)
    _, output = bluetoothctl("devices")
    return parse_devices(output.splitlines())


@dataclass
class ControllerState:
    mac: str | None = None
    name: str | None = None
    connected: bool = False
    paired: bool = False


def remembered_controller() -> tuple[str | None, str | None]:
    try:
        saved = json.loads(SETTINGS_FILE.read_text())
        return saved.get("mac"), saved.get("name")
    except (OSError, json.JSONDecodeError):
        return None, None


def remember_controller(mac: str, name: str) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps({"mac": mac, "name": name}, indent=2) + "\n")


def ps4_inputs_enabled() -> bool:
    """Read the bridge's runtime-only input gate; absence defaults to enabled."""
    try:
        return PS4_INPUT_GATE.read_text().strip() != "0"
    except OSError:
        return True


def set_ps4_input_gate() -> None:
    """Apply the sidebar toggle without stopping or disconnecting the gadget."""
    try:
        PS4_INPUT_GATE.write_text("1\n" if st.session_state.ps4_input_gate else "0\n")
        st.session_state.pop("ps4_input_gate_error", None)
    except OSError as error:
        st.session_state.ps4_input_gate_error = str(error)


def controller_state() -> ControllerState:
    """Get the selected controller's live BlueZ connection state."""
    _, paired_output = bluetoothctl("devices", "Paired")
    paired = parse_devices(paired_output.splitlines())
    saved_mac, saved_name = remembered_controller()
    preferred_mac = st.session_state.get("controller_mac") or saved_mac
    controller_words = ("dualsense", "wireless controller", "playstation")
    candidate = next(((mac, name) for mac, name in paired if mac == preferred_mac), None)
    candidate = candidate or next(
        ((mac, name) for mac, name in paired if any(word in name.lower() for word in controller_words)),
        None,
    )
    if candidate is None and saved_mac:
        candidate = (saved_mac, saved_name or "Remembered PS5 Controller")
    if candidate is None:
        return ControllerState()
    mac, name = candidate
    _, details = bluetoothctl("info", mac)
    return ControllerState(
        mac=mac, name=name, connected="Connected: yes" in details,
        paired="Paired: yes" in details and "Bonded: yes" in details,
    )


@st.cache_resource
def input_reader() -> ControllerReader:
    return ControllerReader()


@st.cache_resource
def vibration_output() -> ControllerVibration:
    return ControllerVibration()


def stick_value(raw: int, inverted: bool = False) -> int:
    """Normalise either the usual signed or 0–255 joystick range to -100…100."""
    value = raw / 32767 if abs(raw) > 255 else (raw - 128) / 127
    if inverted:
        value = -value
    return max(-100, min(100, round(value * 100)))


def trigger_value(raw: int) -> int:
    return max(0, min(100, round(raw / (255 if raw <= 255 else 1023) * 100)))


def active_tile(label: str, active: bool) -> str:
    css = "active" if active else ""
    return f'<div class="input-tile {css}">{escape(label)}</div>'


def axis_bar(label: str, value: int) -> str:
    # Bars are centred at zero so left/down and right/up are visually distinct.
    width = abs(value) / 2
    side = "positive" if value >= 0 else "negative"
    position = 50 if value >= 0 else 50 - width
    return (f'<div class="axis"><div class="axis-label">{escape(label)} <span>{value:+d}</span></div>'
            f'<div class="axis-track"><i class="axis-zero"></i><b class="{side}" '
            f'style="left:{position:.1f}%;width:{width:.1f}%"></b></div></div>')


@st.fragment(run_every=0.12)
def controller_tester() -> None:
    reader = input_reader()
    path, buttons, axes = reader.snapshot()
    st.subheader("Live controller test")
    if not path:
        st.warning("No Linux controller input is available yet. Turn the controller on and connect it; this test starts automatically when `/dev/input/event*` appears.")
        return
    st.caption(f"Reading {path} — press buttons or move sticks to test them live.")
    dpad = {"Up": axes.get(17) == -1 or buttons.get(544, 0) > 0,
            "Down": axes.get(17) == 1 or buttons.get(545, 0) > 0,
            "Left": axes.get(16) == -1 or buttons.get(546, 0) > 0,
            "Right": axes.get(16) == 1 or buttons.get(547, 0) > 0}
    button_map = [("Square", 308), ("Cross", 304), ("Circle", 305), ("Triangle", 307),
                  ("L1", 310), ("R1", 311), ("L2 button", 312), ("R2 button", 313),
                  ("Create", 314), ("Options", 315), ("PS", 316), ("L3", 317), ("R3", 318),
                  ("Touchpad", 330)]
    tiles = "".join(active_tile(name, buttons.get(code, 0) > 0) for name, code in button_map)
    tiles += "".join(active_tile(f"D-pad {name}", pressed) for name, pressed in dpad.items())
    left_x, left_y = stick_value(axes.get(0, 0)), stick_value(axes.get(1, 0), inverted=True)
    right_x, right_y = stick_value(axes.get(3, 0)), stick_value(axes.get(4, 0), inverted=True)
    lt, rt = trigger_value(axes.get(2, 0)), trigger_value(axes.get(5, 0))
    bars = "".join([axis_bar("Left stick X", left_x), axis_bar("Left stick Y", left_y),
                     axis_bar("Right stick X", right_x), axis_bar("Right stick Y", right_y),
                     axis_bar("L2 trigger", lt), axis_bar("R2 trigger", rt)])
    st.markdown(f'<div class="input-grid">{tiles}</div><div class="axis-grid">{bars}</div>', unsafe_allow_html=True)


@st.fragment(run_every=4)
def controller_vibration_test() -> None:
    """Render manual rumble controls; this does not consume PS4 output."""
    st.subheader("Controller vibration test")
    st.caption(
        "Send a short classic-rumble test directly to the connected DualSense. "
        "PS4 game vibration is forwarded automatically by the bridge."
    )
    if not controller_state().connected:
        st.warning("Connect the DualSense before running a vibration test.")
        return

    settings, duration = st.columns(2)
    with settings:
        intensity = st.slider("Intensity", 10, 100, 60, 5, key="vibration_intensity")
    with duration:
        duration_ms = st.select_slider(
            "Duration",
            options=[250, 500, 750, 1000, 1500],
            value=500,
            format_func=lambda value: f"{value / 1000:g} s",
            key="vibration_duration",
        )

    light, heavy, both, stop = st.columns(4)
    requested: tuple[int, int, str] | None = None
    if light.button("Light motor", use_container_width=True):
        requested = (0, intensity, "Light-motor")
    if heavy.button("Heavy motor", use_container_width=True):
        requested = (intensity, 0, "Heavy-motor")
    if both.button("Both motors", type="primary", use_container_width=True):
        requested = (intensity, intensity, "Dual-motor")

    output = vibration_output()
    if stop.button("Stop", use_container_width=True):
        try:
            was_active = output.stop()
            st.session_state.vibration_result = (
                "success", "Vibration stopped." if was_active else "No vibration test is active."
            )
        except VibrationError as error:
            st.session_state.vibration_result = ("error", str(error))
    elif requested is not None:
        strong, weak, label = requested
        try:
            path = output.play(
                strong_percent=strong,
                weak_percent=weak,
                duration_ms=duration_ms,
            )
            st.session_state.vibration_result = (
                "success", f"{label} test sent at {intensity}% for {duration_ms} ms through {path}."
            )
        except (VibrationError, ValueError) as error:
            st.session_state.vibration_result = ("error", str(error))

    if result := st.session_state.get("vibration_result"):
        level, message = result
        (st.success if level == "success" else st.error)(message)


def pair_and_connect(mac: str, name: str) -> tuple[bool, str]:
    """Bond a controller with one long-lived pairing agent, then remember it."""
    messages: list[str] = []
    _, existing = bluetoothctl("info", mac)
    bluetoothctl("power", "on")
    bluetoothctl("pairable", "on")
    # Clicking Pair after a fresh scan is an explicit request for a new bond.
    # Remove an old record first so a controller paired on another SD card does
    # not connect briefly with a mismatched link key and then drop its HID link.
    if "Paired: yes" in existing:
        bluetoothctl("disconnect", mac)
        _, output = bluetoothctl("remove", mac)
        messages.append(f"$ bluetoothctl remove {mac}\n{output}")
        time.sleep(1)

    process = subprocess.Popen(
        ["bluetoothctl", "--agent", "NoInputNoOutput", "--timeout", "55"],
        text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, bufsize=1,
    )
    assert process.stdin is not None
    for command in ("power on", "pairable on", "agent NoInputNoOutput", "default-agent", f"pair {mac}"):
        process.stdin.write(command + "\n")
        process.stdin.flush()
    output_lines: list[str] = []
    deadline = time.monotonic() + 45
    while process.poll() is None and time.monotonic() < deadline:
        assert process.stdout is not None
        ready, _, _ = select.select([process.stdout], [], [], 0.25)
        if not ready:
            continue
        line = process.stdout.readline()
        if not line:
            continue
        output_lines.append(line)
        normalized = line.lower()
        if "pairing successful" in normalized or "failed to pair" in normalized:
            break
    if process.poll() is None:
        process.stdin.write("quit\n")
        process.stdin.flush()
    try:
        trailing, _ = process.communicate(timeout=5)
        output = "".join(output_lines) + trailing
    except subprocess.TimeoutExpired:
        process.kill()
        output, _ = process.communicate()
    messages.append("$ bluetoothctl (pairing agent session)\n" + output.strip())
    bluetoothctl("trust", mac)
    _, connect_output = bluetoothctl("connect", mac, timeout=30)
    messages.append(f"$ bluetoothctl connect {mac}\n{connect_output}")
    _, details = bluetoothctl("info", mac)
    messages.append(f"$ bluetoothctl info {mac}\n{details}")
    if any(value not in details for value in (
        "Paired: yes", "Bonded: yes", "Trusted: yes", "Connected: yes",
    )):
        return False, "\n\n".join(messages)
    remember_controller(mac, name)
    return True, "\n\n".join(messages)


st.set_page_config(page_title="PS5 Controller Bluetooth", page_icon="🎮", layout="wide")
st.markdown("""
<style>
.block-container { max-width: 900px; padding-top: 2.4rem; }
.status-card { border-radius: 16px; padding: 1.1rem 1.25rem; margin: .25rem 0 1.5rem; }
.connected { background: #0d2d22; border: 1px solid #1d8059; }
.disconnected { background: #302018; border: 1px solid #96502d; }
.input-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(105px,1fr)); gap:9px; margin:10px 0 20px; }
.input-tile { border:1px solid #3c4354; background:#171a22; border-radius:10px; padding:11px 8px; text-align:center; color:#aeb5c5; font-weight:600; }
.input-tile.active { background:#2d69db; border-color:#8db4ff; color:#fff; box-shadow:0 0 16px #2d69db88; transform:translateY(-1px); }
.axis-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px 22px; }
.axis-label { display:flex; justify-content:space-between; font-size:.86rem; color:#c3cada; margin-bottom:5px; }
.axis-label span { font-family:monospace; color:#8db4ff; }
.axis-track { height:12px; background:#171a22; border-radius:99px; position:relative; overflow:hidden; }
.axis-zero { position:absolute; left:50%; top:0; bottom:0; width:1px; background:#e0e4ed88; z-index:1; }
.axis-track b { position:absolute; top:2px; bottom:2px; border-radius:99px; }
.axis-track b.positive { background:#3b82f6; }.axis-track b.negative { background:#b66dff; }
@media(max-width:640px) { .axis-grid { grid-template-columns:1fr; } }
</style>
""", unsafe_allow_html=True)


@st.fragment(run_every=4)
def live_connection_status() -> None:
    state = controller_state()
    if state.mac is None:
        st.sidebar.warning("No PS5 controller paired")
        st.sidebar.caption("Pair a controller from the main page to see its live status here.")
    elif state.connected:
        st.sidebar.success("● Connected")
        st.sidebar.caption(state.name)
        st.sidebar.code(state.mac, language=None)
    else:
        st.sidebar.error("● Disconnected" if state.paired else "● Pairing needed")
        st.sidebar.caption(state.name)
        st.sidebar.code(state.mac, language=None)


def ps4_input_control() -> None:
    if "ps4_input_gate" not in st.session_state:
        st.session_state.ps4_input_gate = ps4_inputs_enabled()
    st.sidebar.divider()
    st.sidebar.subheader("PS4 USB bridge")
    st.sidebar.toggle(
        "Controller inputs enabled",
        key="ps4_input_gate",
        on_change=set_ps4_input_gate,
        help="The USB controller stays connected and authenticated. Off sends a neutral state and ignores DualSense input.",
    )
    if error := st.session_state.get("ps4_input_gate_error"):
        st.sidebar.error(f"Could not change input state: {error}")
    elif ps4_inputs_enabled():
        st.sidebar.success("Inputs are passing through")
    else:
        st.sidebar.warning("Inputs are blocked (neutral)")
    st.sidebar.caption("Defaults to enabled after every Pi reboot.")


def set_ps4_session_network() -> None:
    target = "wifi" if st.session_state.ps4_session_wifi else "hotspot"
    ok, detail = request_ps4_network(target)
    if ok:
        st.session_state.ps4_network_message = detail
        st.session_state.pop("ps4_network_error", None)
    else:
        st.session_state.ps4_session_wifi = not st.session_state.ps4_session_wifi
        st.session_state.ps4_network_error = detail or "unknown error"


def ps4_network_control() -> None:
    current = ps4_network_state()
    observed = st.session_state.get("ps4_network_observed")
    if "ps4_session_wifi" not in st.session_state or (
        current in ("wifi", "hotspot") and observed != current
    ):
        st.session_state.ps4_session_wifi = current == "wifi"
    st.session_state.ps4_network_observed = current
    st.sidebar.divider()
    st.sidebar.subheader("PS4 management network")
    st.sidebar.toggle(
        "Use normal Wi-Fi for this session",
        key="ps4_session_wifi",
        on_change=set_ps4_session_network,
        help=(
            "On disables ShubhPi-PS4 and manually joins the previously active "
            "Wi-Fi profile. This never changes the PS4 bridge or controller."
        ),
    )
    if error := st.session_state.get("ps4_network_error"):
        st.sidebar.error(f"Could not change networking: {error}")
    elif current == "wifi":
        st.sidebar.success("Normal Wi-Fi active (temporary)")
        st.sidebar.caption(
            "The hotspot returns automatically after reboot or after leaving "
            "and re-entering PS4 mode."
        )
    elif current == "hotspot":
        st.sidebar.success("Hotspot active: ShubhPi-PS4")
        st.sidebar.caption("Switching this on will disconnect the hotspot client.")
    else:
        st.sidebar.warning("Management network is changing…")


def project_mode_control() -> None:
    st.sidebar.divider()
    st.sidebar.subheader("Project mode")
    st.sidebar.caption("Current mode: PS4 bridge")
    if st.sidebar.button("Switch to MR Star", type="primary", use_container_width=True):
        ok, detail = request_mode("mr-star")
        if ok:
            st.sidebar.success("Switching to MR Star…")
            st.sidebar.info(
                "The hotspot will disappear. Reconnect through normal Wi-Fi, "
                "or use USB Ethernet at http://10.0.0.1/."
            )
        else:
            st.sidebar.error(f"Could not switch modes: {detail or 'unknown error'}")


live_connection_status()
ps4_input_control()
ps4_network_control()
project_mode_control()
state = controller_state()
st.title("PS5 Controller")
if state.connected:
    st.markdown(f'<div class="status-card connected"><b>● Connected</b><br>{state.name} is ready to use on this Raspberry Pi.</div>', unsafe_allow_html=True)
elif state.mac:
    if state.paired:
        st.markdown(f'<div class="status-card disconnected"><b>● Not connected</b><br>{state.name} is remembered. Press <b>PS</b> on the controller to reconnect.</div>', unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="status-card disconnected"><b>● Pairing needed</b><br>{state.name} is not yet bonded to this Pi.</div>', unsafe_allow_html=True)
else:
    st.markdown('<div class="status-card disconnected"><b>● No controller paired</b><br>Put the controller in pairing mode, then scan below.</div>', unsafe_allow_html=True)
st.caption("Live connection status refreshes every 4 seconds. This does not modify the RGB-light project.")

_, info = bluetoothctl("show")
if "Powered: yes" not in info:
    st.error("Bluetooth is not powered on. Run `bluetoothctl power on` on the Pi, then refresh.")
    st.stop()

st.subheader("Pair a controller")
st.write("1. Hold **PS + Create** until the controller light bar flashes rapidly.")
if st.button(f"Scan nearby devices ({SCAN_SECONDS}s)", type="primary"):
    with st.spinner("Scanning nearby Bluetooth devices…"):
        st.session_state.devices = scan_devices()

devices = st.session_state.get("devices", [])
if devices:
    choices = {f"{name} — {mac}": (mac, name) for mac, name in devices}
    selected = st.selectbox("Discovered devices", list(choices), index=None, placeholder="Choose your controller")
    if selected and st.button("Pair, trust, and connect", type="primary"):
        mac, name = choices[selected]
        with st.spinner(f"Pairing {mac}…"):
            ok, log = pair_and_connect(mac, name)
        if ok:
            st.session_state.controller_mac = mac
            st.success("Controller paired, trusted, and connected.")
        else:
            st.error("Could not complete the connection. Put the controller back into pairing mode and try again.")
        with st.expander("Bluetooth command output"):
            st.code(log, language="text")
elif "devices" in st.session_state:
    st.info("No devices found. Keep the controller flashing and scan again.")

st.divider()
st.subheader("Live controller test")
test_enabled = st.session_state.get("controller_test_enabled", False)
if not test_enabled:
    st.caption("Start this only when you want to check button and joystick input.")
    if st.button("Start live controller test", type="primary"):
        st.session_state.controller_test_enabled = True
        st.rerun()
else:
    if st.button("Stop live controller test"):
        st.session_state.controller_test_enabled = False
        st.rerun()
    # Use the same Pi address the browser used for Streamlit.  This avoids
    # keeping a network-specific address here when the SD card is moved.
    request_host = st.context.headers.get("host", "localhost:8501")
    tester_host = request_host.rsplit(":", 1)[0]
    components.iframe(f"http://{tester_host}:8505", height=960, scrolling=False)

controller_vibration_test()

with st.expander("Current Bluetooth controller"):
    st.code(info or "No Bluetooth controller found.", language="text")
