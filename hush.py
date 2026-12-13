#!/usr/bin/env python3
"""
hush — Make your OMEN hush. Manual low-power mode toggle for Linux laptops.

Usage:
    hush status
    hush watch [--interval 2]
    hush on [--brightness 25] [--gpu] [--no-display] [--no-cpu]
    hush off [--gpu]
    hush toggle
    hush apply [--on-login]
    hush gpu [integrated|hybrid]
    hush bar [install|uninstall|enable|disable|status]
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

STATE_DIR = Path.home() / ".local" / "state" / "hush"
STATE_FILE = STATE_DIR / "state.json"
AUTOSTART_FILE = Path.home() / ".config" / "autostart" / "hush-apply.desktop"

EXT_UUID = "hush@komovaar"
EXT_SRC_DIR = Path(__file__).resolve().parent / "gnome-extension" / EXT_UUID
EXT_DST_DIR = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / EXT_UUID

BAT_DIR = Path("/sys/class/power_supply/BAT0")
BOOST_FILE = Path("/sys/devices/system/cpu/cpufreq/boost")
GOV_FILE = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
EPP_FILE = Path("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
BACKLIGHT_DIR = Path("/sys/class/backlight/amdgpu_bl1")

DEFAULT_MONITOR = "eDP-1"
LOW_MODE = "1920x1200@60.000"
HIGH_MODE = "1920x1200@144.000"


def read_text(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def write_sysfs(path: Path, value: str, allow_sudo: bool = True) -> bool:
    """Write to a sysfs file, falling back to sudo tee if needed."""
    if read_text(path) == value:
        return True
    try:
        path.write_text(f"{value}\n")
        return True
    except PermissionError:
        cmd = ["sudo", "tee", str(path)] if allow_sudo else ["sudo", "-n", "tee", str(path)]
        res = subprocess.run(
            cmd,
            input=f"{value}\n",
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if res.returncode != 0:
            if allow_sudo:
                print(f"  [warn] Failed to write {path}: {res.stderr.strip()}", file=sys.stderr)
            return False
        return True
    except OSError as e:
        print(f"  [warn] Cannot write {path}: {e}", file=sys.stderr)
        return False


def run_cmd(cmd: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def get_tuned_profile() -> str | None:
    if not shutil.which("tuned-adm"):
        return None
    res = run_cmd(["tuned-adm", "active"])
    if res.returncode == 0:
        # "Current active profile: balanced"
        m = re.search(r"Current active profile:\s*(\S+)", res.stdout)
        if m:
            return m.group(1)
    return None


def set_tuned_profile(profile: str, allow_sudo: bool = True) -> bool:
    if not shutil.which("tuned-adm"):
        return False
    if get_tuned_profile() == profile:
        return True
    res = run_cmd(["tuned-adm", "profile", profile])
    if res.returncode != 0 and allow_sudo:
        res = run_cmd(["sudo", "tuned-adm", "profile", profile])
    if res.returncode != 0:
        print(f"  [warn] tuned-adm failed: {res.stderr.strip()}", file=sys.stderr)
        return False
    return True


def get_gpu_mode() -> str | None:
    if not shutil.which("supergfxctl"):
        return None
    res = run_cmd(["supergfxctl", "-g"])
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return None


def get_pending_gpu_mode() -> str | None:
    if not shutil.which("supergfxctl"):
        return None
    res = run_cmd(["supergfxctl", "-P"])
    if res.returncode == 0:
        val = res.stdout.strip()
        if val and val.lower() not in ("none", "unknown"):
            return val
    return None


def set_gpu_mode(mode: str) -> bool:
    if not shutil.which("supergfxctl"):
        print("  [warn] supergfxctl not found; skipping GPU mode change.", file=sys.stderr)
        return False
    # supergfxctl expects capitalized mode names: Integrated, Hybrid, AsusMuxDgpu, etc.
    norm = mode.strip().capitalize()
    current = get_gpu_mode()
    pending = get_pending_gpu_mode()
    effective_pending = (
        pending if (pending and (not current or pending.lower() != current.lower())) else None
    )
    if current and current.lower() == norm.lower() and not effective_pending:
        print(f"  [ok] GPU mode already {current}")
        return True
    if effective_pending and effective_pending.lower() == norm.lower():
        print(f"  [ok] GPU mode -> {norm} already pending (log out and back in to apply)")
        return True
    res = run_cmd(["supergfxctl", "-m", norm])
    if res.returncode != 0:
        print(f"  [warn] supergfxctl failed: {res.stderr.strip() or res.stdout.strip()}", file=sys.stderr)
        return False
    out_lower = res.stdout.strip().lower()
    if "no action required" in out_lower:
        print(f"  [ok] GPU mode -> {norm} (no logout required)")
    elif "reboot" in out_lower:
        print(f"  [ok] GPU mode -> {norm} (reboot to apply)")
    else:
        print(f"  [ok] GPU mode -> {norm} (log out and back in to apply)")
    return True


def get_display_mode(monitor: str = DEFAULT_MONITOR) -> str | None:
    if not shutil.which("gdctl"):
        return None
    res = run_cmd(["gdctl", "show"])
    if res.returncode != 0:
        return None
    # Look for current mode line under monitor, e.g. "1920x1200@144.000"
    m = re.search(r"(\d+x\d+@[\d.]+(?:\+vrr)?)", res.stdout)
    return m.group(1) if m else None


def set_display_mode(mode: str, monitor: str = DEFAULT_MONITOR) -> bool:
    if not shutil.which("gdctl"):
        print("  [warn] gdctl not found; skipping refresh rate change.", file=sys.stderr)
        return False
    res = run_cmd([
        "gdctl", "set",
        "--logical-monitor", "--primary",
        "--monitor", monitor,
        "--mode", mode,
    ])
    if res.returncode != 0:
        print(f"  [warn] gdctl failed: {res.stderr.strip()}", file=sys.stderr)
        return False
    return True


def get_brightness() -> tuple[int, int] | None:
    cur = read_text(BACKLIGHT_DIR / "brightness")
    mx = read_text(BACKLIGHT_DIR / "max_brightness")
    if cur is not None and mx is not None:
        return int(cur), int(mx)
    return None


def set_brightness_percent(pct: int, allow_sudo: bool = True) -> bool:
    br = get_brightness()
    if not br:
        return False
    _, mx = br
    pct = max(5, min(100, pct))
    target = int(mx * pct / 100)
    return set_brightness_raw(target, allow_sudo=allow_sudo)


def set_brightness_raw(val: int, allow_sudo: bool = True) -> bool:
    if not (BACKLIGHT_DIR / "brightness").exists():
        return False
    # Prefer logind D-Bus SetBrightness so no sudo prompt is needed in user sessions.
    if shutil.which("gdbus"):
        res = run_cmd([
            "gdbus", "call", "--system",
            "--dest", "org.freedesktop.login1",
            "--object-path", "/org/freedesktop/login1/session/auto",
            "--method", "org.freedesktop.login1.Session.SetBrightness",
            "backlight", BACKLIGHT_DIR.name, str(val),
        ])
        if res.returncode == 0:
            return True
    return write_sysfs(BACKLIGHT_DIR / "brightness", str(val), allow_sudo=allow_sudo)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except (OSError, json.JSONDecodeError):
            pass
    return {"active": False}


def save_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")


def get_power_info() -> dict:
    bat_status = read_text(BAT_DIR / "status") or "Unknown"
    bat_cap = read_text(BAT_DIR / "capacity") or "?"
    power_uw = read_text(BAT_DIR / "power_now")
    energy_uwh = read_text(BAT_DIR / "energy_now")
    energy_full_uwh = read_text(BAT_DIR / "energy_full")

    power_w = int(power_uw) / 1e6 if power_uw and power_uw.isdigit() else None
    eta_str = ""
    if power_w and power_w > 0.1 and energy_uwh and energy_full_uwh:
        e_now = int(energy_uwh) / 1e6
        e_full = int(energy_full_uwh) / 1e6
        if bat_status == "Discharging":
            hrs = e_now / power_w
            eta_str = f"~{hrs:.1f}h remaining"
        elif bat_status == "Charging":
            hrs = max(0.0, (e_full - e_now) / power_w)
            eta_str = f"~{hrs * 60:.0f}m to full"

    return {
        "status": bat_status,
        "capacity": bat_cap,
        "power_w": power_w,
        "eta": eta_str,
    }


def format_power_line(info: dict) -> str:
    w_str = f"{info['power_w']:.2f} W" if info["power_w"] is not None else "n/a"
    eta = f" ({info['eta']})" if info["eta"] else ""
    return f"{w_str} [{info['status']}, {info['capacity']}%{eta}]"


def cmd_status(_args: argparse.Namespace) -> int:
    state = load_state()
    active_str = "ON" if state.get("active") else "OFF"
    info = get_power_info()

    boost = read_text(BOOST_FILE)
    gov = read_text(GOV_FILE) or "?"
    epp = read_text(EPP_FILE) or "?"
    tuned = get_tuned_profile() or "n/a"
    gpu_mode = get_gpu_mode()
    if gpu_mode:
        pending_gpu = get_pending_gpu_mode()
        if pending_gpu and pending_gpu.lower() != gpu_mode.lower():
            gpu_mode = f"{gpu_mode} (pending: {pending_gpu})"
    else:
        gpu_mode = "n/a"
    br = get_brightness()
    br_str = f"{round(100 * br[0] / br[1])}%" if br else "n/a"
    mode = get_display_mode() or "n/a"

    print(f"Hush Mode      : {active_str}")
    print(f"Power Usage    : {format_power_line(info)}")
    print(f"CPU Boost      : {'ON' if boost == '1' else 'OFF' if boost == '0' else '?'}  (governor={gov}, epp={epp})")
    print(f"GPU Mode       : {gpu_mode}")
    print(f"Tuned Profile  : {tuned}")
    print(f"Display        : {mode} | Brightness: {br_str}")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    interval = max(0.5, args.interval)
    samples: list[float] = []
    print("Watching power usage (Ctrl+C to stop)...")
    try:
        while True:
            info = get_power_info()
            w = info["power_w"]
            if w is not None:
                samples.append(w)
                avg_w = sum(samples) / len(samples)
                min_w = min(samples)
                max_w = max(samples)
                stats = f" | avg {avg_w:.2f} W (min {min_w:.2f}, max {max_w:.2f})"
            else:
                stats = ""
            line = f"\rPower: {format_power_line(info)}{stats}   "
            sys.stdout.write(line)
            sys.stdout.flush()
            time.sleep(interval)
    except KeyboardInterrupt:
        print()
        return 0


def install_autostart() -> None:
    AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
    script_path = Path(__file__).resolve()
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Hush Low-Power Apply\n"
        f"Exec={sys.executable} {script_path} apply --on-login\n"
        "Hidden=false\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    AUTOSTART_FILE.write_text(content)


def remove_autostart() -> None:
    try:
        AUTOSTART_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def apply_low_power(
    no_cpu: bool = False,
    no_display: bool = False,
    brightness: int | None = 25,
    allow_sudo: bool = True,
    display_retries: int = 1,
) -> None:
    if not no_cpu:
        if BOOST_FILE.exists():
            if write_sysfs(BOOST_FILE, "0", allow_sudo=allow_sudo):
                print("  [ok] CPU Turbo Boost -> OFF")
        if set_tuned_profile("powersave", allow_sudo=allow_sudo):
            print("  [ok] Tuned profile -> powersave")

    if not no_display:
        for attempt in range(display_retries):
            if set_display_mode(LOW_MODE):
                print(f"  [ok] Display -> {LOW_MODE}")
                break
            if attempt + 1 < display_retries:
                time.sleep(1.0)
        if brightness is not None:
            if set_brightness_percent(brightness, allow_sudo=allow_sudo):
                print(f"  [ok] Brightness -> {brightness}%")


def cmd_on(args: argparse.Namespace) -> int:
    state = load_state()
    if not state.get("active"):
        br = get_brightness()
        state = {
            "active": True,
            "prev_boost": read_text(BOOST_FILE) or "1",
            "prev_tuned": get_tuned_profile() or "balanced",
            "prev_brightness": br[0] if br else None,
            "prev_mode": get_display_mode() or HIGH_MODE,
        }
    else:
        state["active"] = True

    state["no_cpu"] = bool(args.no_cpu)
    state["no_display"] = bool(args.no_display)
    state["target_brightness"] = args.brightness if not args.no_display else None

    print("Enabling low-power mode...")
    apply_low_power(
        no_cpu=args.no_cpu,
        no_display=args.no_display,
        brightness=args.brightness,
        allow_sudo=True,
    )

    if args.gpu:
        prev_gpu = state.get("prev_gpu") or get_gpu_mode() or "Hybrid"
        if set_gpu_mode("Integrated"):
            state["prev_gpu"] = prev_gpu

    save_state(state)
    install_autostart()
    print(f"Power Usage    : {format_power_line(get_power_info())}")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    state = load_state()
    if not state.get("active"):
        return 0
    if args.on_login:
        # Give GNOME Shell / Mutter and gsd-power a moment to finish session startup.
        time.sleep(1.5)
    apply_low_power(
        no_cpu=bool(state.get("no_cpu", False)),
        no_display=bool(state.get("no_display", False)),
        brightness=state.get("target_brightness", 25),
        allow_sudo=not args.on_login,
        display_retries=3 if args.on_login else 1,
    )
    return 0


def cmd_off(args: argparse.Namespace) -> int:
    state = load_state()
    print("Disabling low-power mode (restoring previous settings)...")

    prev_boost = state.get("prev_boost", "1")
    if BOOST_FILE.exists():
        if write_sysfs(BOOST_FILE, prev_boost):
            print(f"  [ok] CPU Turbo Boost -> {'ON' if prev_boost == '1' else 'OFF'}")

    prev_tuned = state.get("prev_tuned", "balanced")
    if set_tuned_profile(prev_tuned):
        print(f"  [ok] Tuned profile -> {prev_tuned}")

    prev_mode = state.get("prev_mode", HIGH_MODE)
    if set_display_mode(prev_mode):
        print(f"  [ok] Display -> {prev_mode}")

    prev_br = state.get("prev_brightness")
    if prev_br is not None:
        if set_brightness_raw(int(prev_br)):
            print("  [ok] Brightness -> restored")

    if getattr(args, "gpu", False) or state.get("prev_gpu"):
        prev_gpu = state.get("prev_gpu", "Hybrid")
        if set_gpu_mode(prev_gpu):
            state.pop("prev_gpu", None)

    state["active"] = False
    save_state(state)
    remove_autostart()
    print(f"Power Usage    : {format_power_line(get_power_info())}")
    return 0


def cmd_gpu(args: argparse.Namespace) -> int:
    if not args.mode:
        mode = get_gpu_mode()
        if mode is None:
            print("GPU Mode       : n/a (supergfxctl not installed or supergfxd not running)")
            return 1
        pending = get_pending_gpu_mode()
        pending_str = f" (pending: {pending})" if pending and pending.lower() != mode.lower() else ""
        print(f"GPU Mode       : {mode}{pending_str}")
        return 0
    return 0 if set_gpu_mode(args.mode) else 1


def cmd_toggle(args: argparse.Namespace) -> int:
    state = load_state()
    if state.get("active"):
        return cmd_off(args)
    return cmd_on(args)


def cmd_bar(args: argparse.Namespace) -> int:
    action = args.action
    has_gnome_ext = shutil.which("gnome-extensions") is not None

    if action == "install":
        if not EXT_SRC_DIR.exists():
            print(f"  [error] Extension source not found: {EXT_SRC_DIR}", file=sys.stderr)
            return 1
        EXT_DST_DIR.parent.mkdir(parents=True, exist_ok=True)
        if EXT_DST_DIR.exists():
            shutil.rmtree(EXT_DST_DIR)
        shutil.copytree(EXT_SRC_DIR, EXT_DST_DIR)
        print(f"  [ok] Installed extension -> {EXT_DST_DIR}")
        if has_gnome_ext:
            res = run_cmd(["gnome-extensions", "enable", EXT_UUID])
            if res.returncode == 0:
                print(f"  [ok] Enabled {EXT_UUID}")
            else:
                print(f"  [info] Log out and back in once so GNOME Shell discovers {EXT_UUID}, then run: hush bar enable")
        return 0

    if action == "uninstall":
        if has_gnome_ext:
            run_cmd(["gnome-extensions", "disable", EXT_UUID])
        if EXT_DST_DIR.exists():
            shutil.rmtree(EXT_DST_DIR)
            print(f"  [ok] Removed {EXT_DST_DIR}")
        else:
            print(f"  [info] Extension not installed at {EXT_DST_DIR}")
        return 0

    if not has_gnome_ext:
        print("  [error] gnome-extensions CLI not found.", file=sys.stderr)
        return 1

    if action in ("enable", "disable"):
        res = run_cmd(["gnome-extensions", action, EXT_UUID])
        if res.returncode != 0:
            print(f"  [warn] gnome-extensions {action} failed: {res.stderr.strip() or res.stdout.strip()}", file=sys.stderr)
            return 1
        print(f"  [ok] {EXT_UUID} -> {action}d")
        return 0

    # status
    installed = EXT_DST_DIR.exists()
    print(f"Extension      : {EXT_UUID} ({'installed' if installed else 'not installed'})")
    if installed:
        res = run_cmd(["gnome-extensions", "info", EXT_UUID])
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if line.strip().startswith(("State:", "Enabled:")):
                    print(f"  {line.strip()}")
        else:
            print("  State: not yet loaded by GNOME Shell (log out and back in)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="hush",
        description="Make your OMEN hush. Manual low-power mode toggle for Linux laptops.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show current power, CPU, GPU, and display status")

    p_watch = sub.add_parser("watch", aliases=["power"], help="Live-monitor power usage")
    p_watch.add_argument("--interval", type=float, default=2.0, help="Refresh interval in seconds (default: 2.0)")

    p_on = sub.add_parser("on", help="Enable low-power mode")
    p_on.add_argument("--brightness", type=int, default=25, help="Target brightness %% (default: 25)")
    p_on.add_argument("--gpu", action="store_true", help="Also switch GPU to Integrated via supergfxctl (requires logout)")
    p_on.add_argument("--no-display", action="store_true", help="Skip display refresh rate & brightness changes")
    p_on.add_argument("--no-cpu", action="store_true", help="Skip CPU boost & tuned profile changes")

    p_off = sub.add_parser("off", help="Disable low-power mode and restore previous settings")
    p_off.add_argument("--gpu", action="store_true", help="Also restore GPU to Hybrid via supergfxctl (requires logout)")

    p_tog = sub.add_parser("toggle", help="Toggle low-power mode on/off")
    p_tog.add_argument("--brightness", type=int, default=25, help="Target brightness %% when turning on (default: 25)")
    p_tog.add_argument("--gpu", action="store_true", help="Also switch GPU mode via supergfxctl")
    p_tog.add_argument("--no-display", action="store_true", help="Skip display changes when turning on")
    p_tog.add_argument("--no-cpu", action="store_true", help="Skip CPU changes when turning on")

    p_apply = sub.add_parser("apply", help="Re-apply active low-power settings (e.g. after login)")
    p_apply.add_argument("--on-login", action="store_true", help="Wait briefly for GNOME session startup and avoid sudo prompts")

    p_gpu = sub.add_parser("gpu", help="Show or switch GPU mode via supergfxctl")
    p_gpu.add_argument("mode", nargs="?", choices=["integrated", "hybrid"], help="Target GPU mode")

    p_bar = sub.add_parser("bar", help="Manage the GNOME top-bar power indicator extension")
    p_bar.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["install", "uninstall", "enable", "disable", "status"],
        help="Extension action (default: status)",
    )

    args = parser.parse_args()
    handlers = {
        "status": cmd_status,
        "watch": cmd_watch,
        "power": cmd_watch,
        "on": cmd_on,
        "off": cmd_off,
        "toggle": cmd_toggle,
        "apply": cmd_apply,
        "gpu": cmd_gpu,
        "bar": cmd_bar,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
