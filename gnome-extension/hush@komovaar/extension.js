import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const POLL_INTERVAL_SEC = 2;
const BAT_DIR = '/sys/class/power_supply/BAT0';
const STATE_FILE = GLib.build_filenamev([
    GLib.get_home_dir(),
    '.local',
    'state',
    'hush',
    'state.json',
]);

function readTextFile(path) {
    try {
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            return null;
        return new TextDecoder().decode(bytes).trim();
    } catch {
        return null;
    }
}

function findAmdgpuPowerPath() {
    const hwmonBase = '/sys/class/hwmon';
    try {
        const dir = Gio.File.new_for_path(hwmonBase);
        const enumerator = dir.enumerate_children(
            'standard::name',
            Gio.FileQueryInfoFlags.NONE,
            null
        );
        let info;
        while ((info = enumerator.next_file(null)) !== null) {
            const name = info.get_name();
            const label = readTextFile(`${hwmonBase}/${name}/name`);
            if (label === 'amdgpu') {
                const candidate = `${hwmonBase}/${name}/power1_input`;
                if (GLib.file_test(candidate, GLib.FileTest.EXISTS))
                    return candidate;
            }
        }
    } catch {
        // Ignore if hwmon is unavailable
    }
    return null;
}

function readPowerInfo() {
    const status = readTextFile(`${BAT_DIR}/status`) || 'Unknown';
    const capacity = readTextFile(`${BAT_DIR}/capacity`) || '?';
    const powerUw = readTextFile(`${BAT_DIR}/power_now`);
    const energyUwh = readTextFile(`${BAT_DIR}/energy_now`);
    const energyFullUwh = readTextFile(`${BAT_DIR}/energy_full`);

    const powerW = powerUw && /^\d+$/.test(powerUw) ? parseInt(powerUw, 10) / 1e6 : null;
    let eta = '';
    if (powerW !== null && powerW > 0.1 && energyUwh && energyFullUwh) {
        const eNow = parseInt(energyUwh, 10) / 1e6;
        const eFull = parseInt(energyFullUwh, 10) / 1e6;
        if (status === 'Discharging') {
            const hrs = eNow / powerW;
            eta = `~${hrs.toFixed(1)}h left`;
        } else if (status === 'Charging') {
            const mins = Math.max(0, (eFull - eNow) / powerW) * 60;
            eta = `~${Math.round(mins)}m to full`;
        }
    }

    return {status, capacity, powerW, eta};
}

function readCpuTimes() {
    const content = readTextFile('/proc/stat');
    if (!content)
        return null;
    const firstLine = content.split('\n')[0];
    const parts = firstLine.trim().split(/\s+/).slice(1).map(Number);
    if (parts.length < 4)
        return null;
    const idle = parts[3] + (parts[4] || 0);
    const total = parts.reduce((a, b) => a + b, 0);
    return {idle, total};
}

function readRamInfo() {
    const content = readTextFile('/proc/meminfo');
    if (!content)
        return null;
    let totalKb = 0;
    let availKb = 0;
    for (const line of content.split('\n')) {
        if (line.startsWith('MemTotal:'))
            totalKb = parseInt(line.split(/\s+/)[1], 10);
        else if (line.startsWith('MemAvailable:'))
            availKb = parseInt(line.split(/\s+/)[1], 10);
    }
    if (!totalKb)
        return null;
    const usedKb = Math.max(0, totalKb - availKb);
    const pct = Math.round((usedKb / totalKb) * 100);
    return {
        usedGb: (usedKb / 1048576).toFixed(1),
        totalGb: (totalKb / 1048576).toFixed(1),
        pct,
    };
}

function readHushActive() {
    const raw = readTextFile(STATE_FILE);
    if (!raw)
        return false;
    try {
        return Boolean(JSON.parse(raw).active);
    } catch {
        return false;
    }
}

export default class HushExtension extends Extension {
    enable() {
        this._prevCpu = readCpuTimes();
        this._amdgpuPowerPath = findAmdgpuPowerPath();

        this._indicator = new PanelMenu.Button(0.0, 'Hush Power Monitor', false);

        this._panelLabel = new St.Label({
            text: '--W',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._indicator.add_child(this._panelLabel);

        this._powerItem = new PopupMenu.PopupMenuItem('Power: --', {reactive: false});
        this._apuItem = new PopupMenu.PopupMenuItem('APU: --', {reactive: false});
        this._cpuItem = new PopupMenu.PopupMenuItem('CPU: --', {reactive: false});
        this._ramItem = new PopupMenu.PopupMenuItem('RAM: --', {reactive: false});

        this._indicator.menu.addMenuItem(this._powerItem);
        if (this._amdgpuPowerPath)
            this._indicator.menu.addMenuItem(this._apuItem);
        this._indicator.menu.addMenuItem(this._cpuItem);
        this._indicator.menu.addMenuItem(this._ramItem);

        this._indicator.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._hushStatusItem = new PopupMenu.PopupMenuItem('Hush Mode: OFF', {reactive: false});
        this._indicator.menu.addMenuItem(this._hushStatusItem);

        this._toggleItem = new PopupMenu.PopupMenuItem('Toggle Hush Mode');
        this._toggleItem.connect('activate', () => this._runHushToggle());
        this._indicator.menu.addMenuItem(this._toggleItem);

        Main.panel.addToStatusArea(this.uuid, this._indicator);

        this._refresh();
        this._timerId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            POLL_INTERVAL_SEC,
            () => {
                this._refresh();
                return GLib.SOURCE_CONTINUE;
            }
        );
    }

    disable() {
        if (this._timerId) {
            GLib.Source.remove(this._timerId);
            this._timerId = null;
        }
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
        this._prevCpu = null;
        this._amdgpuPowerPath = null;
    }

    _refresh() {
        const power = readPowerInfo();
        if (power.powerW !== null && power.powerW > 0.05) {
            const prefix = power.status === 'Charging' ? '⚡' : '';
            this._panelLabel.set_text(`${prefix}${power.powerW.toFixed(1)}W`);
        } else if (power.status === 'Full' || power.status === 'Not charging') {
            this._panelLabel.set_text('AC');
        } else {
            this._panelLabel.set_text('--W');
        }

        const wStr = power.powerW !== null ? `${power.powerW.toFixed(2)} W` : 'n/a';
        const etaStr = power.eta ? `, ${power.eta}` : '';
        this._powerItem.label.set_text(`Power: ${wStr} (${power.status}, ${power.capacity}%${etaStr})`);

        if (this._amdgpuPowerPath) {
            const rawApu = readTextFile(this._amdgpuPowerPath);
            if (rawApu && /^\d+$/.test(rawApu)) {
                const apuW = parseInt(rawApu, 10) / 1e6;
                this._apuItem.label.set_text(`APU: ${apuW.toFixed(2)} W`);
            } else {
                this._apuItem.label.set_text('APU: n/a');
            }
        }

        const curCpu = readCpuTimes();
        if (curCpu && this._prevCpu) {
            const dTotal = curCpu.total - this._prevCpu.total;
            const dIdle = curCpu.idle - this._prevCpu.idle;
            const cpuPct = dTotal > 0 ? Math.round(((dTotal - dIdle) / dTotal) * 100) : 0;
            this._cpuItem.label.set_text(`CPU: ${cpuPct}%`);
        }
        this._prevCpu = curCpu;

        const ram = readRamInfo();
        if (ram)
            this._ramItem.label.set_text(`RAM: ${ram.usedGb} / ${ram.totalGb} GB (${ram.pct}%)`);

        const active = readHushActive();
        this._hushStatusItem.label.set_text(`Hush Mode: ${active ? 'ON' : 'OFF'}`);
        this._toggleItem.label.set_text(active ? 'Disable Hush Mode' : 'Enable Hush Mode');
    }

    _runHushToggle() {
        const hushBin =
            GLib.find_program_in_path('hush') ||
            GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'hush']);
        try {
            const proc = Gio.Subprocess.new(
                [hushBin, 'toggle'],
                Gio.SubprocessFlags.NONE
            );
            proc.wait_async(null, () => {
                this._refresh();
            });
        } catch (e) {
            logError(e, 'HushExtension: failed to run hush toggle');
        }
    }
}
