# Solar Charging for Rivian

| WARNING: This script is provided as is, without any guarantees it will work for you. Use at your own risk.
| :--- |

This script automates charging a Rivian vehicle using excess solar energy produced by an Enphase PV system. It
dynamically adjusts the vehicle's charging speed (in Amps) to align with the available surplus solar production.
Additionally, it can force charge to a certain level at night in case solar power alone is not enough for your daily
needs.

<img src="https://github.com/user-attachments/assets/b8b6f975-7622-4f93-adc1-34ae48740125" height="500"> &nbsp;
<img src="https://github.com/ostap-korkuna/rivian-charging-automation/assets/44854323/a0b3c539-b300-4fbf-b5b9-7a91d0d7f6ec" height="500"> &nbsp;
<img src="https://github.com/ostap-korkuna/rivian-charging-automation/assets/44854323/96393ac8-1590-437d-bd9d-c5851d172b60" height="500">

**Why not just use the Enphase IQ EV Charger and its native excess solar charging feature?**

I tried it, but was not impressed by how well it adjusts to solar production, mainly because its algorithm is very
conservative, and it can only change the charging speed at 25% increments, while the charger inside the Rivian vehicle
can make more precise adjustments between 8A and 48A with 2A steps.

<img src="https://github.com/ostap-korkuna/rivian-charging-automation/assets/44854323/c6d2e0f3-bd9d-c5851d172b60" height="500">

## Requirements

1. A Rivian vehicle (developed and tested on R1S; R2 is supported, including its plug-state reporting, which differs
   from the R1 — see [The vehicle picture](#the-vehicle-picture))
2. An Enphase solar system (solar gateway)
3. A Raspberry Pi or similar always-on computer/server to run the automation in Docker

## How it works

Every 10 minutes the script reads the solar production from the Enphase gateway using the local API. It checks how
much solar is being exported to the grid, and calculates how many more Amps the EV charger should draw to consume all
the excess solar. Formula: `<Delta Amps> = <Solar export Watts> / 240`. It then uses Rivian's Charging Schedule
feature to set the desired amperage (or disable charging) through the Rivian web API (GraphQL).

At night, the script can either charge to a certain level (configurable) or not charge at all if you want to use
solar energy only.

The algorithm intentionally does not use the home battery to charge the EV during the day, and it will prioritize
charging the home battery if it's below 100%. This is because most home batteries are relatively small (compared to
EV batteries), so there would be little benefit, but it would complicate the algorithm quite a bit.

### What "night" means

Night is when grid charging is allowed, so its definition matters. The automation resolves it in this order:

1. **If a location is set, night is the sun's own window: it opens at local sunset and closes at local sunrise.**
   The sun times are computed inside the app from the standard NOAA solar formulas — no external service, no API
   key. Set the location either in `config.json` (`latitude` / `longitude`) or from the dashboard with the
   **Use my location** button, which saves the browser's location and wins over the config file.
2. **With no location, the fixed `night-time-start` / `night-time-end` hours from `config.json` apply.** The
   dashboard also offers Night starts / Day starts pickers that save manual hours the same way. The shipped
   defaults (start 19, end 7) describe a day of 07:00 to 19:00 — a rounded average day for the USA as a whole, so
   the out-of-box behavior is sane anywhere in the country.

The dashboard states the current definition in plain words under the mode buttons, for example
*"Night: sunset (17:31) to sunrise (07:19). Day: the hours outside that window."*, computed live from the running
configuration, so what the page says is always what the car will do.

### Automation modes

The automation has three modes:

- **OFF** — Automation off
- **DEFAULT** — Use excess solar during the day and charge at full speed at night (to a certain limit)
- **SOLAR_ONLY** — Only charge during the day using excess solar

### Step-by-step algorithm

1. Check if the charger is plugged in. If not — disable charging and exit.
2. If in "default mode" (charge at night): check if it is night time (see above) AND the EV battery state of charge
   is below the set limit — if yes, set to maximum Amperage and exit.
3. Read production data from Enphase: read net consumption (import/export) 5 times, 10 seconds between readings.
   Take the median as Grid Consumption.
4. Calculate the delta Amperage change: `<Grid Consumption> / 240` rounded to 2A steps. Negative consumption
   (exporting) — increase Amperage; positive — decrease it.
5. If the change is tiny (within ±2A), ignore it to avoid flipping.
6. Current Amperage = Amperage from the schedule if charging; if not charging, 0.
7. New Amperage = Current Amperage + Amperage Change. Above 48 → 48; below the 6A floor → 0 (charging disabled;
   a real charger cannot go lower and stay on).
8. If New Amperage != Current Amperage: update the charging schedule with New Amperage.
9. Wait 10 minutes before the next update.

If the Enphase gateway cannot be read, the cycle changes nothing and tries again next time: unreadable data is
never treated as "no solar".

## The dashboard

The container serves a dashboard at `http://<server-ip>:8080`. On a phone, use "Add to Home Screen" to open it like
an app. It shows:

- The vehicle picture, battery level, and plug/charge state. The battery bar carries two markers: the **night
  limit** and the **car's own maximum** (the charge limit set in the car itself). Charging stops at whichever is
  lower, and the page says so.
- Live flow tiles: charging Amps, grid import/export, solar production, and home consumption, each in its own
  color. If the vehicle or Enphase data goes stale, the page says which source and for how long, instead of quietly
  showing old numbers.
- The mode buttons with a plain-language explanation of what the selected mode will do, the day/night definition
  described above, and the controls for it: **Use my location**, the manual **Night starts / Day starts** pickers,
  and the night-limit slider. Saving a control runs a cycle immediately, so the definition line updates within
  seconds.
- A **Run now** button, and the last/next run times.
- **History** of the last two days of cycles, grouped by date (collapsed by default), with an errors-only filter
  and an **Export as Markdown** button that downloads the history with the current settings as context — handy for
  sharing a problem.

## The vehicle picture

The picture on the dashboard is derived from the vehicle linked to your Rivian account: the app reads the vehicle's
own configuration record (trim, wheels, exterior color) and builds the matching render address from Rivian's R2
visualizer. Nothing about the car is hardcoded, so an R2 shows *your* R2. (The older mobile image service predates
the R2 and returns R1 renders only.)

Overrides, if you ever need them, live in `config.json`: `vehicle-image-url` pins an exact image, and
`vehicle-image-trim` / `-wheels` / `-paint` / `-frame` pin the visualizer build codes. If no image can be produced,
the page falls back to a bundled generic render (`web/static/vehicle-fallback.png`); replace that file to change it.

One R2 quirk worth knowing: the R2 does not report the R1's `chargerStatus` field. The app falls back to
`chargerState` (`charging_ready` = unplugged, `charging_scheduled` = plugged in and waiting, `charging_active` =
charging). R1 vehicles are unaffected; their `chargerStatus` wins whenever it is present.

## Setting up

### 1. Check out the code

### 2. Create a config file and authenticate

Copy `charging_automation/config-example.json` as `charging_automation/config.json` and fill in your values.
**[CONFIG-GUIDE.md](CONFIG-GUIDE.md) explains every field in plain language** — what it is, where to find the
value, and worked examples — including the optional location and vehicle-image fields. The short version:

```json
{
    "rivian-user": "my-email@mail.com",
    "rivian-pass": "mysecretpass",
    "enphase-token": "asdkjhsdkjhakdjh.aksdsakd.skdlksajdlksajd",
    "enphase-gateway-sn": "202403011234",
    "enphase-gateway-host": "https://192.168.1.123",
    "night-time-start": 19,
    "night-time-end": 7,
    "latitude": "",
    "longitude": ""
}
```

See `Enphase-token.py` for how to get an authentication token using your Enphase login and password.

Rivian requires 2-factor authentication. Run `python RivianSessionInitOTP.py` once to initiate a Rivian API
session; the automation refreshes it from then on.

> `config.json` holds your Rivian password in plain text — that is how this project works. Keep the folder
> private, on your own machines only. Neither `config.json` nor `rivian-session.json` is baked into the Docker
> image; both are mounted from the host folder, so rebuilding the image never touches them.

### 3. Choose the automation mode

The automation starts in SOLAR_ONLY mode with a 50% night limit. Change these from the dashboard, or by editing
`data/settings.json`. The file is read every cycle. It holds:

| Field | What it is |
| --- | --- |
| `mode` | `OFF`, `DEFAULT`, or `SOLAR_ONLY` |
| `night_limit` | Night charging target in percent, only used by DEFAULT mode |
| `latitude` / `longitude` | Optional. A location saved from the dashboard's **Use my location** button. Wins over the config file's coordinates |
| `night_start` / `night_end` | Optional. Manual night hours saved from the dashboard's pickers. Apply only when no location is set anywhere |

The dashboard's **Reset to the config file** clears the four optional fields.

### 4. Test the script

```shell
cd charging_automation
pip install --no-cache-dir -r requirements.txt
python main.py
```

If the algorithm iteration runs successfully, proceed to the next step to build and run it in Docker.

### 5. Build the Docker image

```shell
docker build -t charging_automation .
```

### 6. Start the service using docker compose

```shell
docker compose up -d
```

### 7. Set your EVSE to always-on

Disable any smart features of your EVSE, so it's always feeding power to the car when plugged in.

## Web UI configuration

Configuration (environment variables in `docker-compose.yml`):

- `WEB_UI_ENABLED`: defaults to `true`. Set to `false` to run only the automation, as before. Flask and waitress
  are then not loaded, so they can be removed from `requirements.txt`.
- `WEB_PASSWORD`: enables HTTP Basic auth (any username). Without it, anyone on your LAN can change the settings.
  Basic auth over plain HTTP is not encrypted, so keep the UI on your LAN (or behind a VPN or an HTTPS reverse
  proxy). Note the **Use my location** button needs a secure context: browsers only share location on HTTPS pages
  (or localhost), so use your HTTPS address for that one tap.
- `WEB_PORT`: defaults to `8080`.
- `WEB_BIND`: host address/port published by Docker, defaults to `8080`. Put it in a `.env` file next to
  `docker-compose.yml`, e.g. `WEB_BIND=127.0.0.1:8081` to use another port and only allow a local reverse proxy.
  The UI uses relative URLs, so it can be served under a sub-path:
  ```nginx
  location /charging/ {
      proxy_pass http://127.0.0.1:8081/;
      proxy_set_header Host $host;
  }
  ```
- `DATA_DIR`: defaults to `data`. Mounted as a volume so history and settings survive container rebuilds.

## Tests

The night-window math (including the sunrise/sunset approximation, pinned against published sun times), the
vehicle-image derivation, and the dashboard settings overrides are covered by unit tests that need only the
standard library:

```shell
python3 -m unittest discover -s tests
```

## How to turn this OFF?

If you want to completely turn OFF and revert any changes made by this script, follow the steps below:

1. Stop the docker container using the `docker stop` command
2. Go to your Rivian App and disable or modify the Charging Schedule set by this automation
3. Reconfigure your EVSE to the desired settings (i.e. disable "always-on")

# Credits

Thank you [Matthew1471](https://github.com/Matthew1471) for building and publishing [Enphase-API](https://github.com/Matthew1471/Enphase-API)

Thank you [kaedenbrinkman](https://github.com/kaedenbrinkman) for publishing [Rivian API Documentation](https://github.com/kaedenbrinkman/rivian-api)
