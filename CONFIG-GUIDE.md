# Config guide: what each field means and where to find it

JSON files cannot hold comments, so the fields in
`charging_automation/config.json` are explained here instead. Every value
that starts with REPLACE_WITH is a placeholder for you to fill in.

## charging_automation/config.json

| Field | What it is | Where to find it |
| --- | --- | --- |
| `rivian-user` | Your Rivian account email | The email you sign in to the Rivian app with |
| `rivian-pass` | Your Rivian account password | Same password as the Rivian app |
| `enphase-token` | Long access token for the IQ Gateway | Printed by `Enphase-token.py` (setup sheet, step 3). Paste the whole token, it is long |
| `enphase-gateway-sn` | Serial number of your IQ Gateway | Printed on the gateway label, and in the Enphase app under Menu, System, Site Details (may show as the Gateway or Envoy serial) |
| `enphase-gateway-host` | Gateway address on the home network | Keep the `https://` and replace the placeholder with the gateway LAN IP, for example `https://192.168.1.50`. Find the IP in your router device list (look for the Envoy or Gateway) or in the Enphase app |
| `night-time-start` / `night-time-end` | The fixed night window's opening and closing hours, 0 to 24 | Used only when latitude and longitude are NOT set; with coordinates, night runs from sunset to sunrise and these hours are ignored. The shipped defaults, start 19 and end 7, describe a day of 07:00 to 19:00, a rounded average day for the USA as a whole. A start of 24 means the window opens at midnight |
| `latitude` / `longitude` | Optional. Where the car charges, decimal degrees (west longitude is negative) | Your home address in any maps app shows both. When both are set, night is the sun's own window: it opens at local sunset and closes at local sunrise, computed inside the app from the standard solar formulas, no external service, and the night-time hours above are ignored. Leave both empty to use the fixed window instead |
| `vehicle-image-url` | Optional. One exact image URL for the dashboard to show | The escape hatch: set it only if nothing below can construct your picture. It wins over everything when set. Leave empty otherwise |
| `vehicle-image-trim` | Optional override, R2 only. Your trim as the lowercase slug Rivian's visualizer uses | Normally leave empty: the picture is derived from your vehicle's own configuration record (next paragraph). Set the three code fields only if that derivation ever produces the wrong car. `performance` is verified; it is the trim part of a build code (a Performance build carries `BLD-PRF2` in its configuration string) |
| `vehicle-image-wheels` | Optional override, R2 only. Your wheel code | The part after `WHL-` in a build code, for example `20AT` for the 20 inch Black Sand All-Terrain wheels |
| `vehicle-image-paint` | Optional override, R2 only. Your paint code | The full `EXP-...` code, for example `EXP-CBL` for Catalina Cove |
| `vehicle-image-frame` | Optional, R2 only. Which view of the car to show | A frame in the visualizer's 360-degree spin, applied to both the derived and the override picture. Verified: `00001` quarter front, `00018` pure side profile (the default), `00037` quarter back |

The dashboard picture is chosen in this order: `vehicle-image-url` if set, then the R2 visualizer address built from the three config code fields, then the same address derived from the linked vehicle's own configuration record, then Rivian's mobile image service. The derivation is the normal path: Rivian's record for your car already carries its trim, paint and wheel option codes, and they translate directly (paint verbatim, the wheel code without its `WHL-` prefix, the trim through a small slug map with the option name as fallback), so a new owner sets nothing and the picture simply follows the car on the account. R1 vehicles skip the visualizer entirely: the mobile service's catalog is correct for them (it predates the R2 and returns R1 renders for it, which is why the R2 needs the visualizer). The older `rivian.com/compimg/...` configurator addresses serve R1 renders only, there is no R2 address there. After changing any vehicle-image value, clear `image_url` in `data/state.json` once (set it to `null`) so the new picture is picked up.

## .env (bundle root)

| Field | What it is |
| --- | --- |
| `WEB_PASSWORD` | Password for the web dashboard. Replace the placeholder with your own before deploying |
| `WEB_BIND` | Dashboard address. Set to the NAS LAN IP and port 8080, so the dashboard only exists on the home network |

## data/settings.json

| Field | What it is |
| --- | --- |
| `mode` | `SOLAR_ONLY` charges only from surplus solar. `DEFAULT` also charges at full speed at night up to `night_limit`. `OFF` pauses the automation. Changeable later from the dashboard |
| `night_limit` | Night charging target in percent, only used by DEFAULT mode |
| `latitude` / `longitude` | Optional. A location saved from the dashboard's "Use my location" button. When set, it wins over the config file's coordinates and night runs from sunset to sunrise for that place |
| `night_start` / `night_end` | Optional. Manual night hours saved from the dashboard's time pickers. They win over the config file's hours, and apply only when no location is set anywhere. The dashboard's "Reset to the config file" clears all four of these fields |

## Safety notes

- `config.json` holds your Rivian password in plain text. That is how this
  project works. Keep this bundle folder private, on your own machines only.
- Neither `config.json` nor `rivian-session.json` is inside the Docker
  image. They are mounted into the container from this folder, so rebuilding
  or updating the image never touches them, and the app can write refreshed
  tokens back to them.
