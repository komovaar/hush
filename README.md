# hush

A lightweight, zero-dependency CLI utility to manually toggle low-power mode on Linux (tailored for HP OMEN 16 / Fedora GNOME Wayland).

## What It Toggles

When you run `hush on`, it saves your current settings to `~/.local/state/hush/state.json` and applies:
- **CPU Turbo Boost:** `OFF` (`/sys/devices/system/cpu/cpufreq/boost`)
- **System Profile:** `tuned-adm profile powersave`
- **Display Refresh Rate:** `1920x1200@60.000` (via `gdctl`)
- **Screen Brightness:** `25%` (configurable via `--brightness`)

When you run `hush off`, it restores your previous settings.

## Usage

```bash
# Check current battery draw, CPU boost, profile, and display settings
./hush.py status

# Enable hush (low-power) mode (default brightness 25%)
./hush.py on

# Enable hush mode with custom brightness
./hush.py on --brightness 35

# Restore previous settings
./hush.py off

# Toggle between on and off
./hush.py toggle
```

## Optional: Install to PATH

```bash
mkdir -p ~/.local/bin
ln -sf ~/Projects/hush/hush.py ~/.local/bin/hush
```

Then you can run `hush on`, `hush off`, `hush status`, or `hush toggle` from anywhere.
