'use strict';

const $ = (id) => document.getElementById(id);
const MODE_LABELS = { OFF: 'Off', SOLAR_ONLY: 'Solar only', DEFAULT: 'Solar + night' };

let settings = null;
let lastStatus = null;
let lastHistory = [];
let errorsOnly = false;
const openDays = new Set();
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
    const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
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
    if (status.image_url && (status.image_url.startsWith('https://') || status.image_url.startsWith('/static/')) && img.src !== status.image_url) {
        img.onload = () => { img.hidden = false; $('car-fallback').setAttribute('hidden', ''); };
        img.src = status.image_url;
    }

    const level = status.battery_level;
    $('battery-level').textContent = level === null ? '--%' : `${Math.round(level)}%`;
    const fill = $('battery-fill');
    fill.style.width = `${level ?? 0}%`;
    fill.classList.toggle('charging', !!status.charging);

    // The car's own maximum, read from the car each cycle. Shown beside the
    // automation's night limit so the two caps are never confused.
    const carLimit = status.vehicle_charge_limit;
    $('car-limit-value').textContent = carLimit === null || carLimit === undefined ? '--%' : `${Math.round(carLimit)}%`;
    const carMarker = $('car-limit-marker');
    carMarker.hidden = carLimit === null || carLimit === undefined;
    if (!carMarker.hidden) carMarker.style.left = `${carLimit}%`;

    const chips = $('vehicle-chips');
    chips.replaceChildren();
    if (status.plugged_in !== null) {
        chips.append(chip(status.plugged_in ? 'Plugged in' : 'Unplugged', status.plugged_in));
        chips.append(chip(status.charging ? 'Charging' : 'Not charging', status.charging));
    }

    let message = status.message || (status.running ? 'Cycle in progress…' : 'Waiting for first cycle…');
    if (status.vehicle_updated_at) message += ` · vehicle data ${formatTime(status.vehicle_updated_at, true)}`;
    $('status-message').textContent = message;

    // Enphase freshness: the automation makes no changes while it cannot
    // read the grid, so a frozen solar timestamp is worth surfacing here
    // instead of leaving it buried in the container logs.
    const warn = $('solar-warning');
    const solarAge = status.solar_updated_at ? Date.now() - new Date(status.solar_updated_at).getTime() : null;
    const stale = solarAge !== null && solarAge > 20 * 60000 && status.mode !== 'OFF';
    warn.hidden = !stale;
    if (stale) warn.textContent = `Enphase data is stale, last read ${formatTime(status.solar_updated_at, true)}. No changes are made while the grid cannot be read.`;

    renderExplainer();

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

    lastHistory = history || [];
    renderHistory(history);

    // Pick up mode changes made elsewhere (another device or a manual edit of settings.json)
    if (status.last_run_finished !== lastFinished) {
        lastFinished = status.last_run_finished;
        loadSettings();
    }
}

function historyRow(entry) {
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
}

// History arrives newest first. Group it into one collapsible section per
// calendar date so the card stays short; the newest date starts open.
function groupHistoryByDate(history) {
    const groups = [];
    for (const entry of history) {
        const d = new Date(entry.time);
        const key = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
        const last = groups[groups.length - 1];
        if (last && last.key === key) {
            last.entries.push(entry);
        } else {
            groups.push({
                key,
                label: d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }),
                entries: [entry],
            });
        }
    }
    return groups;
}

function renderHistory(history) {
    const list = $('history');
    const entries = errorsOnly ? history.filter((entry) => entry.error) : history;
    if (!entries.length) {
        const li = document.createElement('li');
        li.className = 'muted';
        li.textContent = history.length ? 'No errors in the retained history' : 'No cycles yet';
        list.replaceChildren(li);
        return;
    }
    const groups = groupHistoryByDate(entries);
    // Every day starts collapsed; which days are open is the reader's
    // choice and survives the 5-second re-render.
    list.replaceChildren(...groups.map((group) => {
        const li = document.createElement('li');
        li.className = 'day';
        const details = document.createElement('details');
        details.open = openDays.has(group.key);
        details.addEventListener('toggle', () => {
            if (details.open) openDays.add(group.key); else openDays.delete(group.key);
        });
        const summary = document.createElement('summary');
        summary.textContent = `${group.label} · ${group.entries.length} ${group.entries.length === 1 ? 'cycle' : 'cycles'}`;
        const rows = document.createElement('ol');
        rows.className = 'history';
        rows.replaceChildren(...group.entries.map(historyRow));
        details.append(summary, rows);
        li.append(details);
        return li;
    }));
}

// The same history as a Markdown document, one table per date, for saving
// or sharing outside the dashboard. The context block carries the settings
// the numbers in the tables were produced under, so a shared export
// explains itself.
function historyToMarkdown(history, context) {
    const lines = ['# Solar Charging History', '', `Exported: ${new Date().toLocaleString([], { hour12: false })}`, ''];
    if (context) {
        const parts = [];
        if (context.mode) parts.push(`Mode: ${MODE_LABELS[context.mode] || context.mode}`);
        if (context.nightLimit !== null && context.nightLimit !== undefined) parts.push(`Night limit: ${context.nightLimit}%`);
        if (context.carLimit !== null && context.carLimit !== undefined) parts.push(`Car maximum: ${Math.round(context.carLimit)}%`);
        if (parts.length) lines.push(parts.join(' · '), '');
        if (context.lastRun) lines.push(`Last run: ${formatTime(context.lastRun, true)}`, '');
    }
    if (!history.length) lines.push('_No cycles yet._', '');
    const cell = (text) => String(text ?? '--').replace(/\|/g, '/');
    for (const group of groupHistoryByDate(history)) {
        lines.push(`## ${group.label}`, '', '| Time | Result | Amps | Grid | Battery |', '| --- | --- | --- | --- | --- |');
        for (const entry of group.entries) {
            let result = entry.message || (entry.mode ? MODE_LABELS[entry.mode] : '--');
            if (entry.error) result += ` (error: ${entry.error})`;
            const amps = entry.amps === null || entry.amps === undefined ? '--' : `${entry.amps} A`;
            const grid = entry.grid_w === null || entry.grid_w === undefined ? '--' : `${entry.grid_w} W`;
            const battery = entry.battery_level === null || entry.battery_level === undefined ? '--' : `${Math.round(entry.battery_level)}%`;
            lines.push(`| ${formatTime(entry.time)} | ${cell(result)} | ${amps} | ${grid} | ${battery} |`);
        }
        lines.push('');
    }
    return lines.join('\n');
}

// One plain sentence under the mode buttons saying what the selected mode
// will actually do, with the live limits filled in.
function renderExplainer() {
    const el = $('mode-explainer');
    if (!el || !settings) return;
    const carLimit = lastStatus?.vehicle_charge_limit;
    if (settings.mode === 'OFF') {
        el.textContent = 'Automation is off. The car follows its own schedule and its own maximum.';
    } else if (settings.mode === 'SOLAR_ONLY') {
        el.textContent = 'Charges from surplus solar by day. No charging at night.';
    } else if (carLimit === null || carLimit === undefined) {
        el.textContent = `Solar by day. At night, grid-charges up to the night limit of ${settings.night_limit}%.`;
    } else {
        el.textContent = `Solar by day. At night, grid-charges up to ${settings.night_limit}%, or the car's maximum of ${Math.round(carLimit)}% if that is lower.`;
    }
    // Define the words the explainer uses. The status payload carries
    // the live night window (when it opens, when it closes, and
    // whether the close is sunrise), so this line always matches the
    // running configuration instead of a fixed guess.
    const def = $('day-night-def');
    if (def) {
        const win = lastStatus?.night_window;
        if (win) {
            const opens = win.opens_at_sunset ? `sunset (${win.opens})` : win.opens;
            const closes = win.closes_at_sunrise ? `sunrise (${win.closes})` : win.closes;
            def.textContent = `Night: ${opens} to ${closes}. Day: the hours outside that window.`;
            def.hidden = false;
        } else {
            def.hidden = true;
        }
    }
}

// The day/night basis controls under the explainer: where the window
// comes from right now (a saved location, the config file's location,
// manual hours, or the config hours), the "Use my location" button,
// and the manual hour pickers. A location, from either source, makes
// the window sun-driven, so the pickers disable while one is in
// effect; the manual hours govern only with no location anywhere.
function renderDayNight() {
    if (!settings) return;
    const status = $('location-status');
    const win = lastStatus?.night_window;
    const hasLocation = settings.latitude !== null && settings.latitude !== undefined;
    const sunDriven = hasLocation || Boolean(win?.opens_at_sunset);
    if (hasLocation) {
        status.textContent = `Location: ${Number(settings.latitude).toFixed(3)}, ${Number(settings.longitude).toFixed(3)} (set from this page). Night follows the sun.`;
    } else if (win?.opens_at_sunset) {
        status.textContent = 'Location from the config file. Night follows the sun.';
    } else if (settings.night_start !== null && settings.night_start !== undefined) {
        status.textContent = 'No location set. Night uses the manual hours below.';
    } else {
        status.textContent = 'No location set. Night uses the config file hours.';
    }
    const start = $('night-start');
    const end = $('night-end');
    start.disabled = sunDriven;
    end.disabled = sunDriven;
    $('save-window').disabled = sunDriven;
    if (document.activeElement !== start) start.value = String(settings.night_start ?? 19);
    if (document.activeElement !== end) end.value = String(settings.night_end ?? 7);
    $('reset-overrides').hidden = !(hasLocation || settings.night_start !== null && settings.night_start !== undefined);
}

function renderSettings() {
    if (!settings) return;
    renderPill();
    renderExplainer();
    renderDayNight();
    document.querySelectorAll('#mode-buttons button').forEach((button) => {
        button.setAttribute('aria-checked', String(button.dataset.mode === settings.mode));
    });
    if (!sliderActive) $('night-limit').value = settings.night_limit;
    $('night-limit-value').textContent = `${$('night-limit').value}%`;
    $('night-limit-row').classList.toggle('disabled', settings.mode !== 'DEFAULT');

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
        settings = await api('api/settings');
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
        settings = await api('api/settings', change);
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
        renderStatus(await api('api/status'));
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

    $('export-logs').addEventListener('click', () => {
        const context = {
            mode: settings?.mode,
            nightLimit: settings?.night_limit,
            carLimit: lastStatus?.vehicle_charge_limit,
            lastRun: lastStatus?.last_run_finished,
        };
        const blob = new Blob([historyToMarkdown(lastHistory, context)], { type: 'text/markdown' });
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = `solar-charging-history-${new Date().toISOString().slice(0, 10)}.md`;
        link.click();
        URL.revokeObjectURL(link.href);
    });

    $('history-errors').addEventListener('click', (event) => {
        errorsOnly = !errorsOnly;
        event.currentTarget.setAttribute('aria-pressed', String(errorsOnly));
        renderHistory(lastHistory);
    });
    $('history-expand').addEventListener('click', () => {
        const entries = errorsOnly ? lastHistory.filter((entry) => entry.error) : lastHistory;
        groupHistoryByDate(entries).forEach((group) => openDays.add(group.key));
        renderHistory(lastHistory);
    });
    $('history-collapse').addEventListener('click', () => {
        openDays.clear();
        renderHistory(lastHistory);
    });

    // Manual window hours: whole hours only, matching the config
    // model. Night starts in the evening (12:00 to 00:00), day starts
    // in the morning (00:00 to 12:00).
    const startSelect = $('night-start');
    for (let h = 12; h <= 24; h++) {
        const option = document.createElement('option');
        option.value = String(h);
        option.textContent = h === 24 ? '00:00' : `${String(h).padStart(2, '0')}:00`;
        startSelect.append(option);
    }
    const endSelect = $('night-end');
    for (let h = 0; h <= 12; h++) {
        const option = document.createElement('option');
        option.value = String(h);
        option.textContent = `${String(h).padStart(2, '0')}:00`;
        endSelect.append(option);
    }

    // Saving a new basis also asks for a cycle right away, so the
    // definition line above reflects the change within seconds
    // instead of at the next scheduled run.
    async function saveBasis(change) {
        await saveSettings(change);
        try {
            await api('api/run', {});
            setTimeout(loadStatus, 1000);
        } catch (e) { /* the next scheduled cycle picks it up */ }
    }

    $('use-location').addEventListener('click', () => {
        const status = $('location-status');
        if (!navigator.geolocation) {
            status.textContent = 'This browser cannot share a location. Set latitude and longitude in the config file instead.';
            return;
        }
        status.textContent = 'Asking the browser for your location…';
        navigator.geolocation.getCurrentPosition(
            (pos) => saveBasis({ latitude: pos.coords.latitude, longitude: pos.coords.longitude }),
            () => { status.textContent = 'Location was not shared. Nothing changed.'; },
            { timeout: 10000 });
    });
    $('save-window').addEventListener('click', () => {
        saveBasis({ night_start: Number(startSelect.value), night_end: Number(endSelect.value) });
    });
    $('reset-overrides').addEventListener('click', () => {
        saveBasis({ latitude: null, longitude: null, night_start: null, night_end: null });
    });

    $('run-now').addEventListener('click', async () => {
        $('run-now').disabled = true;
        try {
            await api('api/run', {});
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
