# hush

*Make your OMEN hush.*

A lightweight, zero-dependency CLI utility to manually toggle low-power mode on Linux (tailored for HP OMEN 16 / Fedora GNOME Wayland).

## What It Toggles

When you run `hush on`, it saves your current settings to `~/.local/state/hush/state.json` and applies:
- **CPU Turbo Boost:** `OFF` (`/sys/devices/system/cpu/cpufreq/boost`)
- **System Profile:** `tuned-adm profile powersave`
- **Display Refresh Rate:** `1920x1200@60.000` (via `gdctl`)
- **Screen Brightness:** `25%` (configurable via `--brightness`)
- **GPU Mode (optional `--gpu`):** Switches to `Integrated` via `supergfxctl` (requires logout/login)

When you run `hush off`, it restores your previous settings.

## Usage

```bash
# Check current power usage, CPU boost, GPU mode, profile, and display settings
./hush.py status

# Live-monitor power usage (current, avg, min, max)
./hush.py watch
# (alias: ./hush.py power --interval 1)

# Enable hush (low-power) mode (default brightness 25%)
./hush.py on

# Enable hush mode + switch GPU to Integrated via supergfxctl
./hush.py on --gpu

# Restore previous settings
./hush.py off

# Toggle between on and off
./hush.py toggle

# Check or switch GPU mode directly via supergfxctl
./hush.py gpu
./hush.py gpu integrated
./hush.py gpu hybrid

# Install and manage the GNOME top-bar power indicator extension
./hush.py bar install
./hush.py bar status
./hush.py bar enable
./hush.py bar disable
./hush.py bar uninstall
```

## GNOME Top Bar Indicator

`hush bar install` installs a lightweight GNOME Shell extension (`hush@komovaar`) that displays live total wattage in the top bar (e.g. `15.2W`) and opens a dropdown menu on click with:
- Total power draw, battery percentage, and ETA
- APU/GPU package power (via `amdgpu` hwmon)
- CPU % and RAM usage
- Current Hush mode status, GPU mode (via `supergfxctl`), and a quick toggle button (switches GPU mode via `--gpu` and shows a logout/reboot popup dialog when required)

> On Wayland, log out and back in once after `hush bar install` so GNOME Shell discovers the new extension, then run `hush bar enable`.

## Optional: Install to PATH

```bash
mkdir -p ~/.local/bin
ln -sf ~/Projects/hush/hush.py ~/.local/bin/hush
```

Then you can run `hush on`, `hush off`, `hush status`, `hush watch`, or `hush gpu` from anywhere.
