### hush
A lightweight, zero-dependency CLI utility to manually toggle low-power mode on Linux (tailored for HP OMEN 16/Fedora GNOME Wayland).

 What It Toggles

When you run `hush on`, it saves your current settings to `~/.local/state/hush/state.json` and applies:
- **CPU Turbo Boost:** `OFF` (`/sys/devices/system/cpu/cpufreq/boost`)
- **System Profile:** `tuned-adm profile powersave`
- **Display Refresh Rate:** `1920x1200@60.000` (via `gdctl`)
- **Screen Brightness:** `25%` (configurable via `--brightness`)

When you run `hush off`, it restore previous settings.