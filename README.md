# Hoymiles Official for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2023.8%2B-41BDF5.svg)](https://www.home-assistant.io)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Bring a **Hoymiles Micro Storage** system (MS-A2, HiBattery 4020 X / 4020 AC / 1920 AC)
and the **Hoymiles micro inverters** (HiFlow 800, HiFlow Pro 1-in-1 / 2-in-1 / 4-in-1)
into Home Assistant. Everything stays on your LAN: the integration uses the same MQTT
broker the device already talks to, and gives you a ready-made dashboard with **ten
self-drawn Lovelace cards** and a visual **time-of-use (TOU) plan editor**.

**English** · [简体中文](README.zh-Hans.md)

> **This is the preview channel.** New features land here first, so releases can be more
> frequent than the stable one. For the stable release, install **Hoymiles Official**
> from HACS search.

| Where to go next | |
|---|---|
| Install and use it | this page |
| Every card option, in full | **[docs/CARDS.md](docs/CARDS.md)** |

---

## What you get

- **Everything stays local.** The integration reuses Home Assistant's own MQTT
  integration — no cloud account, no vendor app, no second broker. Nothing leaves
  your LAN.
- **One-click device setup.** It lists the devices that already publish on your
  broker, so you pick yours from a dropdown instead of typing identifiers.
- **A dashboard that is ready to use.** Adding a device offers to build a three-view
  dashboard (System / Device / Control): live power flow, the battery stack with
  per-pack SOC and temperature, today's and historical curves, an energy sankey and
  the active alarms.
- **Only what your device can do.** The Control page is built from what the unit
  announces when it starts, and follows it if the profile changes. A function the
  hardware does not have simply has no card, so there are no dead buttons.
- **TOU plans without guesswork.** Read the plan stored on the device, edit day plans
  and the weekday mapping visually, then send it back. The card checks the receipt the
  device returns instead of re-reading the whole week, so a save takes seconds — and
  it tells you when the device did not accept the plan.
- **Ten bundled Lovelace cards**, registered as frontend modules automatically, so
  there is no manual "add resource" step. All of them are self-drawn SVG with
  **no CDN and no third-party card** — they work offline.
- **Works with the firmware you have.** Some firmware builds publish discovery
  messages that Home Assistant rejects. The integration corrects them as they are
  applied, so no firmware update is needed.
- **Trilingual, and the reader decides.** English, Simplified Chinese and German, from
  one switch in the Home Assistant toolbar. The choice applies to every card on the
  page at once, is remembered in the browser, and English is the default. Text **you**
  write can follow too — give `title` / `name` / `label` a map
  (`{en: History, zh: 历史数据, de: Verlauf}`) instead of a string. See
  [docs/CARDS.md](docs/CARDS.md#making-your-own-text-follow-the-language-too).
- **Honest availability.** If the device stops pushing, entities turn `unavailable`
  within 2 minutes instead of showing stale numbers forever.

## Requirements

| Item | Requirement |
|---|---|
| **Home Assistant** | 2023.8 or newer |
| **MQTT integration** | Required, pointed at the same broker as the device |
| **Devices** | Micro Storage: MS-A2, HiBattery 4020 X / 4020 AC / 1920 AC. Micro inverters: HiFlow 800, HiFlow Pro 1-in-1 / 2-in-1 / 4-in-1 |
| **Firmware** | Publishes MQTT discovery under the `homeassistant/` prefix |
| **Recorder** | Optional — only the history chart and the energy sankey need it |

> Different models report different data. Entities and cards leave out what the
device never sends instead of showing a dash forever.

---

## Installation

### HACS (recommended)

1. Open **HACS → Integrations**
2. Click **⋮ (top right) → Custom repositories**
3. Repository: `https://github.com/hoymiles-ha/ha_beta`, category **Integration**
4. Click **Add**, then search for **Hoymiles Official (Beta)** and click **Download**
5. **Restart Home Assistant** — a full restart, not just "Reload config entry"

> A full restart is needed because the new Python modules have to be imported.
> Reloading the config entry alone does not load new code.

### Manually

Copy the whole `custom_components/hoymiles/` folder into your Home Assistant
configuration directory:

```
/config/custom_components/hoymiles/
```

Then **restart Home Assistant**.

On **HAOS / Supervised** use the Samba share or SSH add-on; on **HA Core / Docker**
use `cp -r` or `docker cp`.

### Before you start

- Home Assistant **2023.8+**
- The **MQTT integration** installed, configured and connected
- The device connected to the *same* broker, publishing discovery on `homeassistant/...`

---

## Adding a device

**Settings → Devices & Services → Add integration → "Hoymiles Official".**

The integration scans the retained discovery topics on your broker and lists every
device it finds; pick one from the dropdown. You can also type the identifier
(`dev_id`) by hand — it is `<client_prefix>-<SN>`, or just the SN when no prefix is
configured.

The wizard asks whether to build the bundled dashboard. Say yes and you get the same
three views as every other device — **System**, **Device** and **Control**. The layout
is a template; only the entity ids differ, and edits you make later are kept.

---

## Quick start

After adding the device you have entities and ten cards. The generated dashboard is
usually all you need; a hand-written one looks like this:

```yaml
type: vertical-stack
cards:
  - type: custom:hoymiles-power-flow
    dev_id: MSA-280520260806

  - type: custom:hoymiles-battery
    dev_id: MSA-280520260806

  - type: grid
    columns: 3
    square: false
    cards:
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_system_pv_energy_today
        name: PV today
        unit: kWh
        scale: 0.001
        icon: ☀️
        max: 10
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_battery_discharge_energy_today
        name: Discharged
        unit: kWh
        scale: 0.001
        icon: 🔋
      - type: custom:hoymiles-gauge
        entity: sensor.msa_280520260806_battery_charge_energy_today
        name: Charged
        unit: kWh
        scale: 0.001
        icon: ⚡
```

> Neither card sets `language`, so both use the choice from the toolbar switch -
> English until someone picks otherwise. The gauge tiles are the
> exception — their wording is your own `name`, so write
> those in whichever language you want. See
> [docs/CARDS.md](docs/CARDS.md#how-the-language-is-chosen).

Configuring a TOU plan is covered in [Setting up a TOU plan](#setting-up-a-tou-plan).

---

## The Control page

The Control page shows one card per function the unit currently supports — power,
cut-off SOC, fan, power limits, heating, EMS mode. It is built from what the device
reports about itself, so a model without a fan has no fan card, and a unit whose role
changes gets its cards adjusted on the next start-up.

| EMS mode | What the unit does |
|---|---|
| `general` | Self-consumption; the device decides on its own |
| `mqtt_ctrl` | Follows the power setpoint you send (a lease that must be refreshed) |
| `fine_ctrl` | Follows the fine-control fields (grid power, PV power, cut-offs) |
| `tou_plan` | Runs the time-of-use plan |
| `meter_ctrl` | Follows a virtual meter |

Which modes are offered depends on the role the unit reports (master, single or
slave). `mqtt_ctrl` is a **lease**: the setpoint must keep arriving, so the card's
timer runs inside Home Assistant rather than in the browser. Leave `mqtt_ctrl` — or
restart Home Assistant — and the repeat stops, and the unit returns to its own
control about a minute later.

## Setting up a TOU plan

1. Switch the EMS mode to **`tou_plan`**. The editor appears inside the EMS card of
   the Control page.
2. Press **Read**. Reading is explicit: it replaces what is on screen with what the
   device actually holds. A device with no plan answers "not configured" and stops
   there.
3. Edit a **day plan**. Add segments with a mode (force charge / PV charge /
   discharge), a time window in 15-minute steps, the charge/discharge stop SOCs and
   the power ceilings. Segments are chained, so overlapping or reversed ranges cannot
   be entered; an end of `24:00` fills the rest of the day.
4. Fill in the **week plan**: which day plan runs on each weekday. A day plan that no
   weekday points at is stored on the device but never runs.
5. Press **Save & Activate**. The card switches the unit to `tou_plan`, sends the day
   plans and then the week plan, and checks the receipt the device returns. The device
   accepting the plan is the confirmation — there is no need to read the whole week
   back.

> Day plans and the week plan are two layers. Missing either one means nothing runs.

---

## The cards

| Card | What it does |
|---|---|
| `custom:hoymiles-power-flow` | Wiring schematic of PV1 / PV2 / grid / load / smart plug / storage with live power and animated flow |
| `custom:hoymiles-battery` | Battery stack drawn to match the *actual* pack count (1–4), with per-pack SOC and temperature, the host temperature and the head status display |
| `custom:hoymiles-pack-list` | Compact pack list — SOC bar, temperature, heating flag |
| `custom:hoymiles-history-chart` | Day / month / year curves with date navigation, from long-term statistics |
| `custom:hoymiles-gauge` | Single-value gauge with range switching (e.g. Wh → kWh) |
| `custom:hoymiles-control` | Power on/off, EMS mode, cut-off SOC, fan, power limits, heating, target power, virtual meter, fine control and reboot — and it hosts the TOU editor while the unit is in `tou_plan` |
| `custom:hoymiles-tou-editor` | Visual TOU plan editor, also usable on its own |
| `custom:hoymiles-energy-sankey` | Energy-flow sankey built from long-term statistics |
| `custom:hoymiles-alarms` | Active alarms, decoded to readable text |
| `custom:hoymiles-diagnostics` | Live MQTT log of what the device sends and what Home Assistant sends (administrators only) |

Each card is rooted at `ha-card`, is self-drawn SVG, needs no CDN, and follows the
toolbar language switch.

> The **micro inverters** (HiFlow 800 / HiFlow Pro) get their own set of
> `custom:hoymiles-g2-*` cards and a dashboard of their own; the cards above are the
> storage ones.

**→ Complete option reference for every card: [docs/CARDS.md](docs/CARDS.md)**

> Cards are injected as frontend modules when the integration starts. If the UI does not
> pick up a change, hard-refresh the browser (`Ctrl` + `F5`).

---

## Services

The cards cover everyday use. These services are for automations:

| Service | Purpose |
|---|---|
| `hoymiles.set_ems_mode` | Switch the EMS mode |
| `hoymiles.set_tou_day_plan` | Write one day plan (`day1`…`day8`) |
| `hoymiles.set_tou_week_plan` | Write the weekday → day plan mapping |
| `hoymiles.get_tou_plan` | Read the plan stored for one weekday |
| `hoymiles.set_power_ctrl` / `stop_power_ctrl` | Send a setpoint, and keep re-sending it |
| `hoymiles.set_meter_ctrl` / `stop_meter_ctrl` | Virtual-meter setpoint, repeating |
| `hoymiles.set_fine_ctrl` / `stop_fine_ctrl` | Fine-control fields, repeating |
| `hoymiles.set_phase_output_power` | Set the A/B/C output limits in one call |
| `hoymiles.reboot` | Restart the device |
| `hoymiles.create_dashboard` | (Re)build the bundled dashboard |
| `hoymiles.get_region` / `set_region` | Time zone the device's "today" is measured in |

Target the device with **one** of:

- `device_id` — pick from the device dropdown in the UI (recommended, auto-completes)
- `dev_id` — the identifier string, e.g. `MSA-280520260806`

```yaml
service: hoymiles.set_tou_day_plan
data:
  dev_id: MSA-280520260806
  day_idx: 1
  day_plan:
    - {mode: 1, ts: 0, te: 5, sh: 55, sl: 10, pc: 1000, pd: 1000}
    - {mode: 4, ts: 5, te: 96, sh: 55, sl: 10, pc: 1000, pd: 1000}
```

> ⚠️ `target.device` is **not** supported — Home Assistant forbids the device filter
> there. Use the `device_id` field (device selector) as shown above.

---

## Entities

Entities cover the readings the device publishes — power, energy, temperature, SOC,
pack data and alarms — plus heating `binary_sensor`s, the limits as `number`s, the
EMS mode as a `select`, the power switch, and the TOU status and acknowledgement
sensors.

A reading the device does not publish has no entity, so the list differs by model and
firmware. Nothing has to be configured by hand.

---

## Updates

Updates are handled by HACS. After a vendor release:

- HACS checks at most once every **48 hours**; **Home Assistant also checks on every start**
- When a new version exists you get a badge in the HACS sidebar, an `update` entity under
  **Settings → System → Updates**, and a notification
- Click **Update**, then **restart Home Assistant Core**

> The 48-hour interval is hard-coded in HACS — it is not a configurable option. To check
> immediately, restart Home Assistant, reload the HACS panel, or call
> `homeassistant.update_entity` on the `update` entity (fine in an automation, but do not
> overdo it or GitHub will rate-limit you).

Manual installs are **not** upgraded automatically — copy the files again and restart.

---

## Troubleshooting

| Symptom | What to do |
|---|---|
| No devices listed when adding the integration | Check the MQTT integration is configured and points at the same broker; the device must have connected and sent its retained discovery |
| Entities stay `unknown` | Confirm the `dev_id` case matches the topics exactly; `system/state` is published by master / standalone units only |
| A card is missing | The Control page only draws what the device announces. A function this model does not have has no card by design |
| Card not found / old version | The integration injects the frontend modules at startup — hard-refresh the browser (`Ctrl` + `F5`) |
| TOU save says the device did not accept the plan | The receipt was not `0`. Check that the unit is healthy, then read the plan and send it again; day plans mapped from no weekday are ignored by the device |
| Log: `Invalid config for [switch.mqtt]` | The firmware republished an outdated payload on reconnect; the integration corrects it moments later. Harmless if the entity works |
| Switch state shows `unknown` | By design — the entity is optimistic because the hardware has no readable on/off state |
| All entities `unavailable` | The device is not pushing; two minutes of silence marks it offline |
| Entities do not follow after an update | Do a **full restart** of Home Assistant, not just a config-entry reload |

---

## License

MIT — see [LICENSE](LICENSE).
