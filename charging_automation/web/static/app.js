'use strict';

const $ = (id) => document.getElementById(id);
const MODE_LABELS = { OFF: 'Off', SOLAR_ONLY: 'Solar only', DEFAULT: 'Solar + night' };

let settings = null;
let lastStatus = null;
let lastFinished;  // undefined so the first status poll also loads settings
let sliderActive = false;

async function api(path, body) {
    const options = body === undefined ? {} : {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    };
    const response = await fetch(path, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
}

function formatWatts(w) {
    if (w === null || w === undefined) return '--';
    const abs = Math.abs(w);
    return abs >= 1000 ? `${(abs / 1000).toFixed(1)} kW` : `${Math.round(abs)} W`;
}

function formatTime(iso, withDate = false) {
    if (!iso) return '--';
    const d = new Date(iso);
    const sameDay = d.toDateString() === new Date().toDateString();
    const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return withDate && !sameDay ? `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${time}` : time;
}

function formatRelative(iso) {
    if (!iso) return '--';
    const minutes = Math.round((new Date(iso) - Date.now()) / 60000);
    if (minutes <= 0) return 'now';
    return `in ${minutes} min`;
}

function chip(text, on) {
    const el = document.createElement('span');
    el.className = on ? 'chip on' : 'chip';
    el.textContent = text;
    return el;
}

function renderPill() {
    const pill = $('run-pill');
    const status = lastStatus || {};
    const mode = settings?.mode || status.mode;
    if (status.running) {
        pill.textContent = 'Running…';
        pill.className = 'pill running';
    } else if (status.error) {
        pill.textContent = 'Error';
        pill.className = 'pill error';
    } else {
        pill.textContent = mode ? MODE_LABELS[mode] : 'Idle';
        pill.className = mode && mode !== 'OFF' ? 'pill ok' : 'pill';
    }
}

function renderStatus({ status, history }) {
    lastStatus = status;
    renderPill();

    const img = $('car-image');
    if (status.image_url && status.image_url.startsWith('https://') && img.src !== status.image_url) {
        img.onload = () => { img.hidden = false; $('car-fallback').setAttribute('hidden', ''); };
        img.src = status.image_url;
    }

    const level = status.battery_level;
    $('battery-level').textContent = level === null ? '--%' : `${Math.round(level)}%`;
    const fill = $('battery-fill');
    fill.style.width = `${level ?? 0}%`;
    fill.classList.toggle('charging', !!status.charging);

    const chips = $('vehicle-chips');
    chips.replaceChildren();
    if (status.plugged_in !== null) {
        chips.append(chip(status.plugged_in ? 'Plugged in' : 'Unplugged', status.plugged_in));
        chips.append(chip(status.charging ? 'Charging' : 'Not charging', status.charging));
    }

    let message = status.message || (status.running ? 'Cycle in progress…' : 'Waiting for first cycle…');
    if (status.vehicle_updated_at) message += ` · vehicle data ${formatTime(status.vehicle_updated_at, true)}`;
    $('status-message').textContent = message;

    $('stat-amps').textContent = status.amps === null ? '--' : `${status.amps} A`;

    const solar = status.solar;
    const grid = solar ? solar.grid : status.grid_w;
    const gridEl = $('stat-grid');
    gridEl.textContent = formatWatts(grid);
    gridEl.className = 'value' + (grid === null || grid === undefined ? '' : grid < 0 ? ' export' : ' import');
    $('grid-label').textContent = grid === null || grid === undefined ? 'Grid' : grid < 0 ? 'Exporting' : 'Importing';
    $('stat-solar').textContent = formatWatts(solar?.production);
    $('stat-solar').className = 'value solar';
    $('stat-home').textContent = formatWatts(solar?.consumption);

    $('last-run').textContent = `Last run: ${formatTime(status.last_run_finished, true)}`;
    $('next-run').textContent = status.running ? 'Running now…' : `Next run: ${formatRelative(status.next_run_at)}`;
    $('run-now').disabled = status.running;

    const runError = $('run-error');
    runError.hidden = !status.error;
    runError.textContent = status.error || '';

    renderHistory(history);

    // Pick up mode changes the automation saw (e.g. from the Hubitat dashboard)
    if (status.last_run_finished !== lastFinished) {
        lastFinished = status.last_run_finished;
        loadSettings();
    }
}

function renderHistory(history) {
    const list = $('history');
    list.replaceChildren(...history.map((entry) => {
        const li = document.createElement('li');
        const time = document.createElement('span');
        time.className = 'time';
        time.textContent = formatTime(entry.time, true);
        const msg = document.createElement('span');
        msg.textContent = entry.message || (entry.mode ? MODE_LABELS[entry.mode] : '--');
        const details = document.createElement('span');
        details.className = 'details';
        const parts = [];
        if (entry.amps !== null && entry.amps !== undefined) parts.push(`${entry.amps} A`);
        if (entry.grid_w !== null && entry.grid_w !== undefined) parts.push(`${entry.grid_w} W`);
        if (entry.battery_level !== null && entry.battery_level !== undefined) parts.push(`${Math.round(entry.battery_level)}%`);
        details.textContent = parts.join(' · ');
        li.append(time, msg, details);
        if (entry.error) {
            const err = document.createElement('span');
            err.className = 'err';
            err.textContent = entry.error;
            li.append(err);
        }
        return li;
    }));
    if (!history.length) {
        const li = document.createElement('li');
        li.className = 'muted';
        li.textContent = 'No cycles yet';
        list.append(li);
    }
}

function renderSettings() {
    if (!settings) return;
    renderPill();
    document.querySelectorAll('#mode-buttons button').forEach((button) => {
        button.setAttribute('aria-checked', String(button.dataset.mode === settings.mode));
    });
    if (!sliderActive) $('night-limit').value = settings.night_limit;
    $('night-limit-value').textContent = `${$('night-limit').value}%`;
    $('night-limit-row').classList.toggle('disabled', settings.mode !== 'DEFAULT');
    $('settings-source').textContent = settings.source === 'hubitat' ? 'Synced with Hubitat' : 'Stored locally';

    const marker = $('limit-marker');
    marker.hidden = settings.mode !== 'DEFAULT';
    marker.style.left = `${settings.night_limit}%`;
}

function showSettingsError(error) {
    const el = $('settings-error');
    el.hidden = !error;
    el.textContent = error ? error.message : '';
}

async function loadSettings() {
    try {
        settings = await api('/api/settings');
        showSettingsError(null);
        renderSettings();
    } catch (e) {
        showSettingsError(e);
    }
}

async function saveSettings(change) {
    const controls = document.querySelectorAll('#mode-buttons button, #night-limit');
    controls.forEach((c) => { c.disabled = true; });
    try {
        settings = await api('/api/settings', change);
        showSettingsError(null);
    } catch (e) {
        showSettingsError(e);
    } finally {
        controls.forEach((c) => { c.disabled = false; });
        renderSettings();
    }
}

async function loadStatus() {
    try {
        renderStatus(await api('/api/status'));
    } catch (e) {
        $('run-pill').textContent = 'Offline';
        $('run-pill').className = 'pill error';
    }
}

document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('#mode-buttons button').forEach((button) => {
        button.addEventListener('click', () => {
            if (settings?.mode !== button.dataset.mode) saveSettings({ mode: button.dataset.mode });
        });
    });

    const slider = $('night-limit');
    slider.addEventListener('input', () => {
        sliderActive = true;
        $('night-limit-value').textContent = `${slider.value}%`;
    });
    slider.addEventListener('change', () => {
        sliderActive = false;
        saveSettings({ night_limit: Number(slider.value) });
    });

    $('run-now').addEventListener('click', async () => {
        $('run-now').disabled = true;
        try {
            await api('/api/run', {});
            setTimeout(loadStatus, 1000);
        } catch (e) {
            $('run-now').disabled = false;
        }
    });

    loadStatus();
    setInterval(loadStatus, 5000);
    setInterval(loadSettings, 60000);
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) { loadStatus(); loadSettings(); }
    });
});
