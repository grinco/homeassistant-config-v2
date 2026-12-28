# Self-maintaining dashboards (2026-09-25)

Adding a device should not need a dashboard edit. Everything that lists devices is generated at
render time from the registry; curation is done with **labels in the Home Assistant UI**, never by
adding or removing cards. `tests/dashboards/lint.py` enforces it (C13–C15).

## What happens when you add…

| you add | what appears, with no edit |
|---|---|
| a light, AC, fan, blind, lock or speaker to a room | its room page |
| any other entity you want on a room page | label it **On room page** |
| a metered plug | Energy: graph, meter, kWh charts, *Socket power total*. Mark its switch *Show as: Outlet* — the admin **Devices → To do** list reminds you until you do. That list names each device once and skips a device with a battery sensor: a power station's switches are settings, not a socket (2026-12-03: the Solix C2000 was listed nine times, once per power sensor, by its MQTT overlay switch) |
| a battery device | admin **Devices → Batteries** |
| a device with no room yet | admin **Devices → To do**, linked to its device page |
| a new area on a floor | a Home tile; it opens Home Assistant's own area page until a styled page is added |
| a temperature, humidity, light-level, CO₂, particulate, VOC or pressure sensor in a room | its room page → *Environment*, as a tile with a 24 h trend. Label it `not_on_room_pages` if it is the probe a resolved room sensor reads first, or an appliance's own probe (AC, TRV, purifier, oven). A probe somewhere else in the room stays shown even when it feeds the resolved sensor as a fallback (lint C33) |
| a leak, smoke, gas or CO sensor anywhere | Home → *Needs attention* the moment it trips (via `binary_sensor.any_safety_alarm`, lint C21), named "Smoke — Corridor"; the room card turns red. A leak sensor also gets a block in admin **Water & Outdoors → Water alarm**: state, battery, battery-low and any device setting (alert behaviour) |
| a heating zone (Tado *Zone*) or a water heater | Climate → *Heating & hot water*: zones with target and modes, hot water with its modes (the zone's heating % graph was dropped 2026-11-13: the tile already says Heating or Idle). Radiator valves (`_trv_`) are listed status-only — the climate automation reads their setpoints and never commands them. Hot water also gets a tile in Home → *Quick actions* |
| a camera in a room | Security → Cameras (live snapshot, tap for the stream). A **battery** camera goes in the section's `exclude` list, as the front door does: the snapshot refreshes every few seconds while the tab is open |
| a motion / door / window / leak / smoke / CO sensor in a room | Security → Sensors (two columns). A device with several (a camera's motion / person / animal) is told apart by its own entity name |
| a person | Security → Presence, and admin → Phones |

The one step Home Assistant does not allow to be generated: adding a new plug to the built-in
**Energy dashboard** (Settings → Dashboards → Energy → Individual devices). `tests/climate/wiring.py` fails
until it is done (and when a meter there no longer exists), and the energy digest's copy of the list
must then be updated to match. A plug that is gone for good is deleted (or, for Tuya, disabled) so it
leaves the generated lists too.

The generated graphs chart only entities reading a number now (lint C36): mini-graph-card draws
nothing until every entity it charts has a point in its window, so one plug offline for a day used
to leave the whole Energy socket graph on its loading spinner. That per-plug graph has since been
retired in favour of the socket total (a registry-walking helper, which C13 allows in the generated
Sockets section); the Climate graphs keep the guard. A graph with more than one line keeps its
legend on (lint C37), or its header names only the first line.

## Labels

| label | on | meaning |
|---|---|---|
| `on_room_page` | entity | show it on its room page (anything beyond lights/climate/fans/covers/locks/media). The resolved `sensor.climate_*` readings carry it and show as badges under *Climate* |
| `not_on_room_pages` | entity | keep a default-domain entity off its room page (e.g. the members of a light group) |
| `no_area_needed` | device | a device with no room by nature (phone, cloud account, network gear); keeps it off *To do* |
| `offline_ok` | device | a device that is allowed to be unresponsive; keeps it off the health lists |
| `on_home_page` | entity | pin it to Home → *Around the house* (sensors get a 7-day trend, buttons press on tap). The cat toilet's visits, weight and *Clean litter box now* carry it |

**"Sleeping here" (2026-11-27, lint C48).** Every room page carries one more generated card, the first
under *Automation*: the room's `input_boolean.sleeping_*` as a full-width tile. Other `input_boolean`
rules on the page exclude it. Rooms without a toggle show nothing there (`show_empty: false`).

**Status (2026-12-26, lint C56).** Every room page opens with a *Status* heading: a badge for each window, door,
leak, smoke, CO and gas sensor in the area, found by device class, coloured when open or alarming. Tap for details.
A new sensor shows by itself; a room with none shows no heading. Windows are Tado's open-window detection
(a temperature drop), not contacts. The front door is `binary_sensor.house_front_door`: the alarm panel's contact, with
the lock's own only while the panel is unreachable, because the lock's stuck at "open" for hours that day. The wired contact wins everywhere (operator,
2026-12-27): the Home room card skips binary sensors labelled `not_on_room_pages`, and lint C57 fails a card
that reads the lock's own contact. While the panel is offline a stuck lock contact can still show as open.

## Rules the generators use

- **Metered socket:** a device with a switch and its own power sensor (not Powercalc) and no climate
  entity. Its main switch is the shortest switch id on the device. Outlet-class switches that are not
  a main switch are listed as *Outlets without metering*.
- **Room page:** one skeleton for every room, with only the area id different (C14). Lights, climate
  (+ labelled temperature/humidity/CO₂ badges), air, blinds & locks, media, labelled extras, and a
  low-priority *Automation* row (Magic Areas light control and presence).
- **Environment (2026-10-07):** every room page generates a tile for each sensor in its area whose
  device class is environmental (temperature, humidity, illuminance, CO₂, CO, PM1/2.5/10, VOC, AQI,
  pressure, NO₂, ozone, sound pressure), plus the Zigbee VOC index and the Philips allergen index,
  which have no class and are matched by their `_voc_index` / `_allergen_index` id suffix.
  Tiles show the reading's own name only (lint C38: at most 14 characters, unique in the room);
  a second reading of the same kind in a room gets a short registry name saying where it is
  (*Desk temp.*, *Wall humidity*, *Purifier PM2.5*, *Dining lux*) - name a new one the same way.
  Resolved room sensors (label `on_room_page`) show as plain
  *Temperature* / *Humidity* / *CO₂*; device sensors show their reading first, then the device.
  Before this a room page showed only the three resolved readings, as small heading badges, so a
  terrace light level, a purifier's PM2.5 and a bedroom's PM2.5/VOC were on no page (lint C18).
  Rule order matters: with `unique: entity` the first matching rule wins, so the labelled,
  fixed-name rules come before the generic one.
- **Native before template.** A room with one instrument per reading gets Magic Areas'
  *aggregates* (temperature, humidity; min 1 entity) labelled `on_room_page` — the bathroom and
  shower do. An aggregate is a mean of every sensor of its class in the area, so lint **C20**
  requires exactly one: a second thermometer in that room means it needs a resolved template.
  Rooms the climate automation acts on keep their template chains: an aggregate is a plain MEAN of
  every sensor of a class in the area, which would average the AC's own probe and a TRV on a hot
  radiator into the reading the automation regulates.
- **Room card heating/cooling:** taken from what ANY climate device in the room is *doing*
  (`hvac_action`), falling back to its mode only for devices that report no action (the Samsung
  ACs). A Tado zone sits in mode `auto` permanently, so its mode says nothing. Tested by executing
  the card's own JavaScript: `tests/dashboards/roomcard.py`.
  A device that reports `idle` is believed, even in mode `cool`. A heating zone and a cooling AC
  at once read **Heating + cooling** in amber: by design the boiler baseline and the AC never fight
  (climate design M6), so that is a fault to see, not a state to normalise (review 2026-10-09).
- **Climate → Temperature / Humidity (2026-10-11):** generated — every sensor labelled
  `on_room_page` of that class in an area on a floor, named after its area, one colour per room
  shared by the tiles and the 24 h graph (lint C13 now covers both sections). Use `floor_id(entity)`,
  not `floor_id(area_id)`: the area-id form resolved area `bedroom` to the *name* of another area,
  "Bedroom", and dropped or misfiled rooms.
- **Security → Sensors (2026-10-31):** grouped by room, a subtitle per area and its sensors under it.
  A sensor is named for what it is (Motion, Leak, Window, Smoke, CO); only when a room has two of
  a kind does the device name decide (Entrance Door, Entrance PIR, Tamper), with the room's own
  name and words like *zone*, *open*, *presence* stripped. A Paradox zone that is its room's only
  alarm zone reads *Alarm zone*. `tests/dashboards/security_names.py` renders the live generator
  and fails on a duplicate name within a room, a name repeating its room, or an ungrouped list:
  the flat list had three tiles all called *Corridor zone open*.
- **One night (lint C22):** dashboards compute night exactly as the climate loop does — the alarm in
  `armed_night`, the schedule only while the alarm itself is unavailable.
- **Climate guides sit behind an (i) (lint C39, 2026-11-13).** On Climate and Climate — advanced a
  heading is a name of at most 22 characters, and status lines state facts only ("Isolated: Office",
  "Manual: Bedroom (until 14:00)"). Each section's explanation is a markdown `<details>` whose
  `<summary>` is the `mdi:information-outline` icon: closed by default, per viewer, no helper, no
  popup integration. The settings gear is a button badge on *Automatic climate*. The five
  manual-until stamps, the away-since stamp and the breaker counters' − / reset / + buttons are gone:
  the status lines already name an active hold or a tripped unit, and the breaker clears itself.
- **Climate — advanced is compact (lint C41, 2026-11-13).** Two sections, house-wide and per room, so
  a wide screen fills one row. Each room is its heading plus Day | Night: the Auto, Filter and
  Warm-up switches are tap-to-toggle heading badges, coloured when on (names only, so all three fit
  beside the room name at 390 px). No breaker counters: the Circuit breaker line names a tripped
  unit. *Safety limits always* opens its dialog on tap rather than toggling, so one stray tap cannot
  turn safety off. 3,859 → 1,602 px at 1280; 4,013 → 2,952 px on a phone.
- **Security at a glance (lint C47, 2026-11-13).** The alarm panel's health is one line under the
  Alarmo card, and since 2026-12-07 it says only what is wrong (panel not online, not ready to arm
  while disarmed, battery under 12.2 V, the wall panel disagreeing with Alarmo); a healthy panel
  leaves it empty. Last motion gives the date only when it is not today; Live view is a plain
  button (the camera's own state was always "Recording"). Front door: the door and lock battery are heading badges and the
  lock tile carries lock/unlock on its own row; the left-unlocked / left-open warnings stay. Front
  door camera: the last-motion picture is 16:9 and covers its card; the PIR is only a heading badge.
  Cameras: two per row at 16:9 (still images, tap for live). Presence stays. C47: Security names
  each entity once, badges included, and a health reading shows as a card only when abnormal.
- **Comfort: one row per room (lint C34, 2026-11-13).** Each automated room is one row: the target
  the automation uses now (night while `binary_sensor.lighting_night` is on, day otherwise) as a
  tile with − / + on two-thirds of the width, and that room's air-filter switch on the last third.
  The row is a bare button-card holding the two tiles in custom fields (`2fr 1fr`); a room with no
  air filter gets the target tile alone.
- **Show what is active, say the rest in one line (lint C46, C40e, 2026-11-13).** Energy: each AC
  card shows only above 10 W, and "All air conditioners are off." stands in when the total is below
  10 W; the socket generator lists sockets drawing 2 W or more and ends with one line naming the idle
  ones ("6 idle · Toilet down · ..."). Security: rooms whose sensors all read off collapse into one
  "All clear in N other rooms" line (it listed the rooms until 2026-12-07); room headings use
  Home's room-card names, from the generator's `names` map (S5 in `security_names.py`); a room with anything on, unavailable or unknown keeps all its
  cards (`show_all` in the generator's config lists every room, which `security_names.py` uses so
  every name is still checked). Climate: one generated card per room in *Rooms*, temperature as the
  line and humidity as a second state (no second line, so no legend), with the two all-rooms graphs
  kept for both trends; the Auto badge on *Automatic climate* is the toggle (the separate toggle tile
  repeated it) and the status is two short lines. C40(e): an entity appears once on the Climate tab,
  badges included, so the Outside heading no longer repeats the outdoor temperature from the badge
  row.
- **Folding is for long lists with nothing on the right (lint C45, 2026-11-13).** Foldable
  (`expander-card`, heading as title card, open by default): Home's Downstairs, Upstairs, Needs
  attention and Comfort; Security's Sensors and Cameras. Every other section stays a plain heading,
  because its heading carries something on the right (a toggle, a reading, the settings gear) that
  the fold chevron would take (operator: keep the action rather than the fold). `storage-id`
  `<view>-<heading-slug>` makes a browser remember a fold (per device, not per user), except Needs
  attention, which reopens on every load so a remembered fold cannot hide the next alarm. Inside an
  expander, cards that share a line are a `grid` row and the expander lays out as a grid with an 8 px
  gap, so spacing matches the section. Lookups by heading go through `sec_heading` / `sec_cards`;
  that closed two silent holes (C34 with no Comfort section, C30 inside a folded Needs attention).
  Quick actions shares the Weather section, so it follows Weather on a phone while the floors keep
  their shared row on wide screens. A fold-everything pass was tried and reverted the same day.
- **Floors side by side, collapsible, three across (lint C44, 2026-11-13).** Home shows each floor's
  room cards in a section of its own (Downstairs, Upstairs), placed together after Weather and Needs
  attention, so from two columns up they sit side by side. Each floor is an `expander-card`
  (MelleD/lovelace-expander-card, Marketplace) whose title card is the floor heading: tap it to fold
  the floor; `storage-id` makes each phone remember its own choice. Rooms are three across; the room
  card adapts to its own width with a CSS container query (`extra_styles`), so below 170 px the icon
  and lamp shrink, humidity hides and the status line clips to one line. The upstairs rooms had begun
  two screens down on a phone. Floor jump buttons were tried and dropped (operator). C10 and C13 find
  the floor generators inside the expander (`sec_heading`, `sec_cards`).
- **Appliances is a glance (lint C43, 2026-11-13).** Three sections, one card style (the one-row
  stat pill). *Kitchen* is one row of three compact cards (a grid card, so it stays three across
  on a phone; template `vg_kitchen`): a 64px sketch of the real model that glows or bubbles while it
  runs, the state, and a detail line: while a program runs, the time left and progress (a
  delayed start says when it will be done); otherwise the program, the cavity temperature only while still hot (50 °C or more) and the door
  only when open (2026-12-07); and a
  set kitchen timer (the oven's and cooktop's alarm clock) at any time. Tested by executing the
  card's own JavaScript: `tests/dashboards/kitchencard.py`. They are watched, never driven from Home
  Assistant (operator). No program picker, no Pause/Resume/Stop.
  *Vacuum*: its commands inline on one row; battery and room only while it is off the dock (the
  tile already names its state; suction was dropped, its select reads unknown almost always).
  *Car*: the lock inline, a line naming open doors or windows only when one is open, location,
  range, the remote (2026-12-07). No settings (switches, numbers,
  connectivity, the vacuum map: they live on each device's page) and no badge row (it repeated
  each state). 3,400 → ~800 px on a phone.
- **The Energy tab names each entity once (lint C42, 2026-11-13).** No view badges (AC load, socket
  load and spot price were each also a graph right below), no load badge on the Sockets heading, and
  no statistics-graph: the 14-day modelled-lights chart went, since Home Assistant's own Energy panel
  keeps that history; *Lights (modelled)* now sits under the AC graph in *Load now*. *Electricity
  now* reads the hour-rank sensor and colours itself from the price, so it no longer repeats the
  price graph's entity. 1,595 → ~1,100 px at 1280; 3,098 → 2,626 px on a phone.
- **The Climate tab shows a reading once (lint C40, 2026-11-13).** No forecast (Home's weather card
  has it), no day/night alarm control (Home and Climate — advanced), no hand-placed copy of a reading
  the Temperature/Humidity generators already list, no Tado heating % graphs. The Floors section keeps
  its four numbers, not its graphs: the all-rooms and Outside graphs chart the same data. C40 does not
  see that last cut; a phone render does (7,339 → 5,501 px).
- **Lights:** Magic Areas makes a group per light category as well as `_all_lights`; room pages and
  the Home room card use only `_all_lights` (lint C17, C19).
- **Home tiles:** one `auto-entities` per floor; a `rooms` map in the card config carries only the
  curated name, icon, page and `special` hook per area.
- Curated names, icons and colours for sockets and rooms live as structured data on the generating
  card (`sockets`, `outlets`, `rooms`), which the Jinja reads as `config`. Missing keys fall back to
  the registry name and a default icon.

## The family Home (2026-09-25)

Designed for everyone who picks up a phone in this house — grandparents, guests, children — and
rendered at phone and desktop width before it shipped (`tests/dashboards/render.py`).

- **One tab for everyone.** Climate, Energy, Appliances and Security are visible to the two adult
  accounts only (view `visible:`); guests, kids and anyone new see Home and the room pages. Add a
  user to those views' `visible` list to give them the detail tabs.
- **Home** = greeting, date and the outdoor reading in words; *Needs attention* only when something
  does; a **room card** per area, by floor (2 across on phones, 4 on wide screens — one generator
  per width, lint C9 requires every floor to carry both); **Quick actions** (all lights off, Ask,
  alarm, vacuum); the weather forecast; *Now playing* only while something plays.
- **Room card** (`vg_room_card`): big name, the room's resolved temperature and humidity (found by
  the `on_room_page` label, never by entity id), a plain-words status line (lights, heating /
  cooling, someone here, oven on, window open), a round light button when the room has lights, and
  a red border and headline for leak, smoke, gas or CO. Tapping it opens the room.
- **Room page**: light tiles with a brightness slider; the climate heading carries the readings;
  the room's **comfort controls** (day and night temperature with − / +, automatic climate, air
  filter) come next — they are what the climate automation reads, so changing the unit directly is
  left to its tile's more-info dialog; then fans, blinds & locks, media, labelled extras, and a
  low-key Automation row.
- **One player per physical media box** (2026-11-30, lint C50). Every integration that
  finds a box registers its own device, so the living room had six media cards for three
  boxes: TV, Shield and Denon, each over Cast / Android TV Remote / HEOS / Music Assistant.
  Now the twins are **hidden** in the registry, not just labelled. Hidden entities drop
  out of room pages, *Now playing*, Assist and area/floor targets, but automations can
  still name them.
  - **TV** is a core `universal` player in `configuration.yaml` (`media_player.tv`,
    area Living Room). Cast says what is on and does play/pause. Android TV Remote does
    power. The Denon does volume and the input (TV Audio / Shield / Game …), so the
    Shield is an input, not a card. Entity ids it binds: children `living_room_tv_2` (Cast)
    and `living_room_living_room_tv` (Android TV Remote); volume, mute and input go to
    `home_theater_2` (denonavr). Its children must stay hidden; C50 reads them out of
    `configuration.yaml`. Because it has the area, the Away floor-wide `media_player.turn_off`
    still reaches the TV.
  - The universal `turn_off` switches off only the TV; the Denon follows over HDMI-CEC: in the week before the
    change, every TV-off was followed by Denon-off within a second. If that ever stops,
    add `home_theater_2` to the universal `turn_off`, but not unconditionally, because
    that would also stop HEOS music. The player's on/idle state comes from its children
    (Cast first, then Android TV Remote); if it reads idle while the TV is on after an HA
    update, check the Android TV Remote child first.
  - **Music** is Music Assistant's Denon player (`media_player.home_theater`, since
    2026-11-30, when Spotify was linked in MA). The HEOS twin is hidden. Spotify Connect from a
    phone still lands on the Denon; MA also plays Spotify, Audiobookshelf and announcements to
    it. MA players for the TV, Shield and laptops are disabled in MA itself (operator: not used
    for music); the phones are MA players (Sendspin) with no area, so they stay off the pages.
  - **Rooted Echos play through Music Assistant** (2026-11-30 for EchoMuse, 2026-12-14 for
    VACA). Each one appears twice: the
    voice stack's media player (which Assist speaks through) and its Music Assistant player
    (over Sendspin; music, audiobooks, announcements). Two voice stacks are in use: EchoMuse
    (ESPHome) on the speaker Echos, and VACA (View Assist Companion App, since 2026-12-14) on
    the screen Echos. **The rule is the same for both:** the voice stack's `media_player` is
    hidden, the MA one stays visible, and **both devices carry the same name and the same
    area**. Two different names put the same box on the room page twice with C50 green: C50
    matches twins by area plus device name, since MA devices have no MAC.
    Checklist for each newly rooted Echo:
    1. give both devices the same room-shaped name ("Office Echo Show") and put both in the
       room's area. C50 matches on that pair, so a mismatch is invisible to lint. MA creates
       its device with no area and a generated name such as "VACA amzn_echo_show_5_eb2b
       Sendspin Player", so until it is renamed and placed it does not show on the room page;
    2. hide the voice stack's `media_player`; keep the MA one visible;
    3. VACA only: it exposes its screen, mute, alarm, screen-saver and do-not-disturb
       switches to Assist by default. Turn that off: Assist and Alexa expose room lamps,
       Magic Areas light groups and room climate controls, never a device's own settings.
    VACA's illuminance sensor is a light-level probe in its own spot. The sensor row of the
    "What happens when you add…" table applies (a probe somewhere else in the room stays shown), so it stays in the
    room's *Environment* block; it feeds no resolved room sensor.
- **Wall-screen dashboards** are separate dashboards, one per screen, not in the sidebar
  (`echo-office` for the Office Echo Show 5, landscape: a 960×480 panel, but a **788×394** page viewport). VACA opens it through its
  integration option `default_dashboard`; the device's Refresh button reloads it. Renaming
  the dashboard or its view breaks that path, so update the option in the same change.
  A sections view gets at most two 320 px columns at 788 px, so the page is a row of
  pills (outside temperature, CO₂, microphone; room temperature and humidity moved into the
  climate row on 2026-12-22) over two sections: clock and music on that
  Echo on the left; all lights, the four lamps and one climate row on the right.
  **Draw it at 788×394, never at 960×480.** Measured on the device, 2026-12-26: its
  device-pixel ratio is 1.21875, so the page is laid out in 788×394 CSS pixels. The 2026-12-22 redesign was checked at 960×480, where it fitted;
  on the Echo the page was 462 px tall, and the climate row and the music volume slider were below the edge.
  The section area can be at most 312 px tall (pills and padding take 82). Lamps are therefore
  one-row buttons, not `size: big`, and the clock has `rows: auto`. That leaves the left section
  275 px tall and the right 252. The Stop/Mute overlay sits in the right one: even a fixed card
  adds an 8 px grid gap when it shows.
  `preview.py <storage dir> <prefix> /echo-office/office` draws at that size and fails if the page is taller
  than the screen. The page is hand-curated, the one exception to the rule that everything listing devices is generated
  from the registry: a screen has a fixed size, and a generated list would push controls
  off it. **`lint.py` does not cover it, on purpose** (`DASHBOARDS` names `lovelace` and
  `admin-panel` only): the lint rules describe the generated room and home pages, and this
  page is neither. When the room gains a light or a control, or an entity id it names
  is renamed, edit this page by hand and render it again at 788×394.
  - **WallPanel** (j-a-n/lovelace-wallpanel, from the Marketplace, 2026-12-14) makes the
    screen a panel. Its settings live under a `wallpanel:` key in the `echo-office` config, so
    it is active on no other dashboard. It hides the toolbar and sidebar and goes fullscreen
    (the browser needs one tap after load), so the page has no HA header. After 45 s without
    a touch it shows a screensaver: a dim clock with outside temperature, room temperature
    and CO₂ on black, no photos (`show_images: false`). While the Echo's player
    (`media_player.office_echo_show`) is `playing`, the clock becomes a now-playing block:
    the album cover (208 px, through HA's `entity_picture_local` proxy) beside the time,
    then title, artist and album in fading greys. The cover is the only bright element on
    the screen. The block is `custom:echo-now-playing`, defined in the same `/echo-*`
    module as the voice ring (`lovelace-dashboards/echo-wall-screen.js`). It is a custom
    card. card-mod has no effect on this install (a red-background test changed nothing),
    so a styled markdown card was not an option. A new cover fades in once it has loaded.
    If a load fails, the cover stays hidden and the text remains. The console logs one
    `echo-now-playing:` warning with the URL. The next state pushes retry with a fresh proxy
    token, never the same URL twice in a row, and at most three loads per cover. Only a new
    track starts the count again. The cover is keyed on `entity_picture`, or `media_content_id`
    (stable per track under Music Assistant), so a token rotation alone never refetches a cover
    that has loaded. Paused or idle shows the clock alone. The time is
    checked every second and redrawn only when it changes. `?echo_np` shows the playing
    layout with the last track, on any page carrying the card, for as long as it is in the
    URL:
    `tests/dashboards/render.py np.png "/echo-office/office?echo_np&wp_idle_time=1&wp_fade_in_time=0.1" 788 --height 394`
    passes when the shot shows the cover beside the time, title, artist and album on black. The info box moves every 60 s so a
    static image does not burn in. The Echo's own screen timeout (VACA `screen_timeout`)
    is also 60 s, and applies on top. Nothing locks scrolling: neither WallPanel nor Kiosk
    Mode (NemesisRE/kiosk-mode, which only hides the header and sidebar) can, so the page is
    kept shorter than the screen instead.
    Render the screensaver with
    `tests/dashboards/render.py screensaver.png "/echo-office/office?wp_idle_time=1&wp_fade_in_time=0.1" 788 --height 394`;
    It passes when the clock and the outside temperature, room temperature and CO₂ readings
    are visible on a black background, and no dashboard cards show through. A second project, ha-wall-panel (juju35), is not installed: it is
    young, and a dashboard strategy rather than an add-on, so it replaces the whole
    dashboard. It is a candidate for a trial screen.
  - **The toolbar's empty space.** WallPanel resets the view's top padding. HA 2026.12's own
    `#view` rule outranks it: `padding-top: var(--kiosk-header-height, <header height>)
    !important`. The hidden toolbar therefore left a 56 px gap. The fix is an inline module
    resource, and unlike the WallPanel settings it is **global**: it loads on every page of
    every dashboard. It sets `--kiosk-header-height: 10px` (0 until 2026-12-22, which cut the pills off) on `document.documentElement` while
    the path starts with `/echo-`, and removes it everywhere else. The check re-runs on each
    navigation. Every dashboard not named `echo-…` keeps its header. The module is the one
    `data:` URI entry under Settings → Dashboards → Resources; remove it there. Its whole
    source, to rebuild it, is `lovelace-dashboards/echo-wall-screen.js`; it also draws the
    voice ring below.

  - **Voice ring** (2026-12-14). VACA shows nothing while the Echo listens: stock Alexa's
    blue edge light is gone, and the page gave no sign it had heard the wake word. The same
    module draws a cyan ring round the screen edge from the Echo's `assist_satellite` state:
    breathing while `listening`, sweeping while `processing`, steady while `responding`
    (which also covers announcements), and nothing when `idle` or unavailable. The states
    were checked in the recorder first: each request runs listening → processing →
    responding → idle over 4–8 s. The module reads the frontend's own `hass.states` every
    150 ms rather than opening a subscription. `hass.states` survives a WebSocket reconnect;
    a listener registered at load would not survive a frontend reload. A tick is a few
    property reads, cheap enough to run all day. While the ring shows it stops WallPanel's
    screensaver and keeps resetting its idle timer, for at most 30 s per episode. An episode
    starts when the ring comes on after at least 1 s off. A satellite stuck in one state, or
    flickering with gaps under 1 s, therefore holds for 30 s at most. After that the ring
    stays, and the screensaver returns after WallPanel's own idle time (`idle_time`, 45 s
    here). A single episode longer than 75 s can end on the screensaver. **Known limit:** a
    satellite that drops out for 1 s or more and comes straight back into a ring state,
    over and over, starts a new episode each time and keeps the screen lit. Nothing seen so
    far does that, and the cost is a lit screen. If it happens, cap the total hold per hour. The hold uses
    WallPanel internals (`wallpanel-view`'s `idleSince`, `screensaverRunning()`,
    `stopScreensaver()`, read against v4.69.1). If an update removes them, the ring still
    draws, the hold stops, and the WebView console logs one `echo-ring:` warning (the first
    time the ring shows after the page has been up 10 s).
    The VACA companion app turns the Echo's backlight on (`screen_on_with_wake_word`, on).
    The satellite comes from a path → entity map (`SATELLITES`) in the module. **A new
    `echo-…` screen needs its line there.** Without it, the screen gets the padding fix and
    no ring. Nothing checks this (`lint.py` does not read wall-screen dashboards). A key
    matches its exact dashboard path and the views under it, not a longer name.
    The render checks the drawing, not the wiring. `?echo_ring=listening|processing|responding`
    forces the state (any other value is ignored). While it is in the URL, on any `/echo-*`
    page and not only in renders, the ring stays on and the hold lasts 30 s, as for a stuck
    satellite. So
    `tests/dashboards/render.py ring.png "/echo-office/office?echo_ring=listening" 788 --height 394`
    passes when a cyan band frames all four edges and the cards are drawn as in the plain
    render. The plain render has no band. Adding `&wp_idle_time=1&wp_fade_in_time=0.1` to the
    listening render checks the hold: it fails if the frame is black. The state wiring and
    the animations need the Echo itself, and the episode timing is reasoned, not tested. Say the wake word: the band should breathe while you
    speak, sweep while the request is processed, hold steady during the answer, and fade
    when the satellite returns to `idle` in the recorder.

  - **Muted ring** (2026-12-15). On 2026-12-15 the Echo's microphone was muted for six
    hours with nothing on screen to say so, and the operator talked to a deaf Echo. While
    VACA's mute switch (`switch.vaca_3b916c3cd_mute`, from the path → entity map `MUTES`)
    is `on`, the same band shows in red (`#ff3b30`, the stock Echo's mic-off colour), still
    and with a smaller glow than the voice states, because it can stay on for hours. Red
    and not orange: the theme's own accent is amber, and an orange edge would read as
    decoration. A voice state wins over it. Muted never holds the screensaver; the ring sits
    above it, so the screensaver shows it too. **A new `echo-…` screen needs its line in
    `MUTES` as well.** `?echo_ring=muted` forces it, and
    `tests/render/test_echo_ring.py` (render workflow) checks the colour, that a voice state
    wins, that muted does not hold the screensaver, and the hook, against a stand-in
    `hass` in headless Chromium. That the switch follows the Echo's mute is seen in the
    recorder (on 09:50–15:48 that day), not tested: press mute on the Echo and the red band
    should appear within a second.

  - **Stop and Mute overlay** (2026-12-17). The operator needed a fast way to silence the
    Echo when it wakes on a meeting conversation, and the Echo's hardware mute key does
    nothing under VACA. While the satellite is `listening`, `processing` or `responding`
    (and `input_boolean.office_echo_voice_stopped` and the mute switch are off), the last
    card of the right section, a `custom:button-card` with `position: fixed`, dims the page
    and floats two tiles over about 84 % of the screen: red **Stop**
    (`script.echo_office_stop_talking`) and yellow **Mute** (`script.echo_office_mute`).
    The pills gained one more: *Mic on*, or red *Muted*; a tap toggles the mute
    switch.
    - **What VACA can and cannot do, measured that day.** Its *Interrupt* button only
      forwards a custom action to the closed-source app. Pressed while the reply played, a
      ~140-character reply still ran its full 9.4 s. Pressed while the Echo was still
      listening or thinking, it had nothing to stop. VACA's mute switch is an app setting
      too: it never reaches HA's Wyoming `_muted_changed`, the one path in HA that cancels a
      running pipeline. **Nothing in HA can cancel a VACA request in flight.**
    - **So Stop silences instead of cancelling.** It saves VACA's *Voice volume*
      (`number.vaca_3b916c3cd_voice_volume`, the Android stream her speech plays on) into
      `input_number.office_echo_voice_volume_to_restore` and sets it to 0, then sets the
      flag (which hides the overlay) and presses Interrupt anyway. *Office Echo: restore
      voice after stop* (`automations/echo-office-restore-voice.json`) puts the volume back
      once the satellite has been `idle` for 2 s, so a reply that ends in a question and
      re-opens the mic stays silent too. It also runs at start, on reconnect, and 3 s after
      the saved value changes. A saved value of 0 means nothing to restore. If the volume
      is no longer 0 when it runs (set by hand while silenced), the hand-set value wins and
      only the saved value is cleared (companion review, 2026-12-17). Mute is the
      mute switch plus Stop. *Office Echo: re-arm stop overlay* clears the flag on `idle` or
      a new `listening`. **Silencing is not cancelling:** a request Lara heard is still
      carried out.
    - **Why a flag and not the satellite state.** After an interrupt the app never reports
      the reply finished, so the satellite can stay `responding` until HA's TTS fallback
      timer fires (78 s seen). The overlay must not wait for that, and the voice ring
      still does.
    - **Tested:** on the live device while it was idle, the volume round trip (2 → 0, back
      to 2 after about 3 s) and a hand-set 3 during the silence surviving the restore.
      **Not yet tested:** that volume 0 cuts a sentence already
      playing. Ask a long question, tap Stop mid-answer, and the voice should stop at once.
      To render the overlay, add `idle` to its first visibility condition, render, and put
      it back.

  - **Clipped reply endings: a local VACA patch** (2026-12-17). Lara's replies lost their
    last syllable, worst on short ones. The VACA app (0.14.1) stops its speaker the moment
    HA's audio stream ends, without letting the buffer play out (upstream
    msp1974/ViewAssist_Companion_App #393, also reported on an Echo Show 5). HA cannot make
    the app drain, so `custom_components/vaca/assist_satellite.py` is patched on the
    instance: `_stream_tts` appends 0.4 s of silence to every reply, and the app clips the
    silence instead. The original is kept at `/config/vaca_assist_satellite.py.orig-0.14.1`.
    **A HACS update of VACA overwrites the patch:** check the release notes for a fix to #393
    first, re-apply if there is none, and drop the patch once upstream drains properly. Each
    reply now ends 0.4 s later. Not yet confirmed by ear.

  - **Naming rule: a wall-screen dashboard's URL path starts with `echo-`, and nothing
    else's does.** Dashboards sit at the root (`/echo-office/office`, not under `/lovelace/`). The script's path check is the only scope it has, and nothing enforces the rule
    (`lint.py` does not read these dashboards). Getting it wrong fails in two directions. A
    wall screen named otherwise keeps the 56 px gap: cosmetic, and caught by its render. A
    dashboard named `echo-…` that does not run WallPanel is worse: its header stays, but the
    content loses the padding that clears it and slides underneath.
  - **Checking it after an HA update.** `render.py` drives a real browser as the guest user,
    so WallPanel and the module resource both load and the page render reproduces the gap.
    It passes when the reading pills sit at the top edge (about 4 px down), not 56 px down;
    the 2026-12-14 renders showed both, before and after the module (the screenshots were
    not kept). If the gap returns, HA
    has changed that rule: read the computed `padding-top` of `#view` and the rule behind it.
- *Now playing* lists players that are `playing` **with a title** and an area. `paused` and
  `buffering` were dropped on purpose: a player paused for hours is not "now", and a
  second of buffering is not worth a card that jumps in and out.
  Alexa Media reports title-less "playing" for an idle Echo, which used to put the office
  Echo on Home while the TV, whose Cast twin carried the label, was left out.

## Rendering

`python3 tests/dashboards/render.py out.png /lovelace/home 390` renders any page as the guest user
(token in `~/guest.key`, gitignored by living outside the repo) at any width, full page, and prints
broken cards and console errors. It needs `pip install playwright` and
`python -m playwright install chromium-headless-shell`. The ha-mcp screenshot beta (Puppet add-on,
no host port) is the fallback; it cannot render the admin panel, because the guest is not an admin.

## auto-entities gotcha (lint C16)

A rule's `domain` (or any matcher) must be a string or a `/regex/` — **a list matches nothing,
silently**. The labelled-extras block on every room page used a list from its creation until
2026-09-25, so no labelled switch ever appeared; found when the cat toilet's auto-clean switch
did not. Labelled entities also bypass the `entity_category` exclusion (the label is the opt-in),
which is why Tuya's config-category *Clean now* button and *Auto clean* switch now show.

## Theme: Material You (2026-09-25)

The layout is unchanged; only the look is. HACS installs *Material You Theme* and *Material You
Utilities* (loaded through `frontend.extra_module_url`). The theme is the default for light
and dark. The palette is generated in the browser from a seed colour, so every card that uses
theme variables follows it without an edit.

- Settings are helpers named `<domain>.material_you_<setting>` (house-wide; a per-user suffix
  overrides): `input_text.material_you_base_color` = `#1C7ED6` (EaseIT Blue, brand manual v1.2;
  until 2026-10-12 it was the warm amber `#D08A2E`), `input_select.material_you_spec` = `2025`.
  The seed drives the whole palette, light and dark, so it is the only brand colour the theme
  accepts. What it does NOT accept: Paper `#F6F4EF` / Navy `#101826` as exact surfaces (Material
  You derives surfaces from the seed, so they come out faintly blue), and Space Grotesk / Manrope
  (the theme sets its own font stack). Signal Green is deliberately not used as a fill. The amber of
  a lit room and the orange/blue of heating and cooling are functional colours the cards hard-code;
  they are not part of the brand palette and stay.
- **House colours outside the dashboards (2026-12-22).** `lovelace-dashboards/house-app.css` gives
  Settings, sidebar, dialogs, the subview header and the bottom bar the colours of the `House`
  theme. Material You Utilities loads it from `input_text.material_you_css_file` =
  `/local/house/house-app.css` (`?v=` after an edit). It sets the exact surfaces the seed cannot.
  Making `House` the app's theme was tried and rejected: the bottom bar works only while the theme
  is named Material You (operator: keep the bar). The utilities' own sidebar panel is removed.
- **Keep the spec at 2025.** With `2021`, utilities 2.1.25/2.1.26 threw
  `RangeError: Maximum call stack size exceeded` in `toneDeltaPair` and silently fell back to
  the stock blue palette. There was no visible error, only the wrong colours.
- The theme turns the view tabs into a bottom navigation bar. Full-page renders show it
  floating mid-page because it is `position: fixed`. That comes from the screenshot, not a
  layout bug.
- One device often has an entity from each of several integrations (Android TV Remote, Cast,
  Music Assistant, Denon). Keep the one with real controls on the room page and label the
  others `not_on_room_pages`.

## One layout at every width (2026-10-12)

Rendered at 390 / 820 / 1280 px (`tests/dashboards/render.py`), three things differed by width:

- **Room pages** were one section: a 400 px strip centred on a tablet or laptop. They are now two
  (controls and climate | environment, media, extras), so two columns fill from ~800 px (lint C24).
- **Home room tiles** switched layout at 1024 px, so a tablet got the phone's two tiles per row,
  each stretched to 300 px. The break is now 600 px: two per row on a phone, four from a tablet up
  (lint C25).
- **Main tabs use three columns** (`max_columns: 3`, lint C26). The frontend fits columns of 320 to
  500 px, so 1280 px holds three and 1024 px (a tablet in landscape) holds two; with `max_columns: 4`
  a fourth, empty column was reserved. A section is placed after the previous one, and a tall
  section beside a short one leaves a hole under the short one that `dense_section_placement` does
  NOT fill (rows are as tall as the tallest neighbour). So balance by hand: put sections of similar
  height in the same row, and merge small ones under a short one. Climate is Auto climate + Floors |
  Heating | Outside, then Indoor air | Temperature | Humidity; Home is Rooms (2) | Quick actions, then
  three singles. Climate's Outside section was split at *Air quality — indoors* for this.
- Left alone: the *Environment* heading on a room page is a grid title, larger than the heading
  cards above it.

## Room tiles and their gestures (2026-09-25)

The Home room tiles are one button-card template, `vg_room_card`
(`lovelace-dashboards/button-card-templates.yaml`). Gestures:

- **Tap the card**: open the room's page.
- **Tap the 46 px lamp button**: if anything in the room is lit, turn the room's lights off;
  otherwise on. It uses `light.turn_off` / `light.turn_on` with `target: area_id`, so it needs no
  group and works from the first light. It is lit amber while the room's lights are on.
- **No hold, no double tap.** A long press is invisible, and the family Home must be usable by
  elderly parents, guests and children. The card opens the room, as a tile does everywhere; the
  lamp is a separate button that shows what it does.
- **Trade-off, deliberate:** the lamp turns the whole room off or on, never one light. In a room
  with one lamp on and one off, a tap means "all off", as the old script did.
- The status line does not count lights (2026-10-20, issue #5): on a phone "3 lights on" pushed
  "Someone here" off the card, and the lamp button already shows the lights. Locked by
  `tests/dashboards/roomcard.py`.
- Presence is said both ways (2026-11-13): "Here" (until 2026-12-07 "Someone here", cut to "So…" next to "Heating" on a phone) or "No one here", but only in a room
  whose Magic Areas occupancy entity lists at least one `binary_sensor` in `presence_sensors`.
  Magic Areas makes that entity in every room, sensor or not, and counts speakers and TVs as
  presence; without a real sensor behind it, "No one here" would be a guess, so the card says
  nothing. An occupancy entity that is unavailable or unknown also says nothing. Before this, only occupied rooms said anything, and an empty room looked the same as
  one that cannot tell. Locked by `tests/dashboards/roomcard.py`.

The 2026-09 report that a Kids room tile opened the AC more-info dialog was never proven. The
likely cause was a `perform-action` that did not dispatch, so the card fell back to `more-info` on
the AC entity. The rewrite removes the question: every tap is now `toggle` or `none`. Nothing here
is covered by `tests/climate/`, which is an oracle for the climate loop only. It was verified by
rendering each tile's templates against live state (all twelve) and one real actuation.

## Open items carried from the retired surfacing record (2026-09-23)

- **Both SwitchBot meters were exposed twice**, over BLE and over Matter. The resolved climate
  template read BLE first and fell back to Matter, so the duplicate was load-bearing. The Matter
  bridge was decommissioned on 2026-10-22, so the Matter half is gone; check the BLE-only fallback
  before tidying anything about it.
- **`golemio` and `transit_departures` had produced no entities**, pending a restart. Not
  re-checked in the 2026-11-07 merge.
- **Corridor template sensors emit `''`** when the purifier is unreachable. Open; see
  `docs/climate-control-design.md` §12.

## Redesign 2026-12 (2026-12-22)

Where this section and an older one above disagree about layout or look, this one is right. What
generates the cards (area and label registries, `auto-entities`) did not change.

**The look.** Phone first, a tablet or laptop second. Rooms people use most are large tiles; the
rest, and every action, are small round-icon buttons. A lit room is the brightest thing on the
page. Colours, font and radius come from the `House` theme (light by day, dark with the device),
set per view, on every view (the admin dashboard's too) except `home-classic`, which stays as the
rollback (lint C55). The
default theme stays Material You for its bottom navigation bar, recoloured by `house-app.css`.
No floor plan and no 3D house: the operator ruled both out as impractical.

**Home** fits about one phone screen: one sentence (lights on, who is home), weather, what needs
attention, the rooms behind a Downstairs / Upstairs tab, four actions. From 768 px both floors show
side by side, and the clock and Comfort appear; on a phone Comfort is the Climate page.
Low batteries are one tile, not one per battery.

**Security starts with pictures** (lint C54): the front-door snapshot first, then every camera,
never folded away and never behind a condition. The household looks at them many times a day.

**Climate and Energy** show what is read daily; history, filters and per-device detail are folded.

**Own cards.** `lovelace-dashboards/house-cards.js` holds `house-tabs`, `house-light`,
`house-climate`, `house-bars` and `house-access` (docs/access-view.md). They exist because no installed card does a slide-to-dim button
with a safe scroll, or a target with minus and plus that sends one call after the last tap.
`tests/dashboards/housecards.py` drives them in a browser.

**The Echo wall screen** (`echo-office`) uses the same theme and cards: `house-light`,
one row each for the lamps (big ones do not fit), and one `house-climate` row for the target in effect (day or
night by `binary_sensor.lighting_night`). Draw it with `preview.py ... /echo-office/office`.

**card-mod race.** card-mod styles only cards created after it has loaded. Measured on Home: the
weather card came up without its picture on 3 of 5 cold loads. `house-cards.js` asks such cards to
redraw once card-mod is there: 12 of 12 afterwards.

**Installing.** These are not HACS files, so they are copied by hand:

| Repo | Home Assistant config |
|---|---|
| `lovelace-dashboards/house-cards.js`, `fonts/*.woff2` | `www/house/` |
| `lovelace-dashboards/house-app.css` | `www/house/`, named by `input_text.material_you_css_file` |
| `lovelace-dashboards/house-theme.yaml` | `themes/house/house.yaml`, then reload themes |

Register `/local/house/house-cards.js?v=<first 8 of its sha256>` as a module resource, and change
`v` with every edit, or phones keep the old file for a month.

**Before shipping a change**, `tests/dashboards/preview.py <storage dir> <out prefix> /lovelace/home@390`
draws a candidate dashboard against live states. It refuses every command that would change something.

Figtree is by Erik Kennedy, under the SIL Open Font License 1.1.
