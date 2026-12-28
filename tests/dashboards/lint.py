#!/usr/bin/env python3
"""Does every dashboard card actually render, and do the readings line up?

`tests/climate/` is an expression oracle for the climate loop. It has nothing to
say about dashboards, and on 2026-09-23 that gap cost three broken views: the
whole admin panel stopped rendering because its cards referenced button-card
templates that were defined on a *different* dashboard.

The check that was supposed to catch it walked both dashboards' cards but
compared them against one dashboard's template library, so it passed while being
blind to the only thing that mattered. **A check that cannot fail is worse than
no check** - the same lesson `tests/climate/` was built on, relearned here.

This reads the LIVE dashboards out of `.storage`, which is authoritative; the
JSON under `lovelace-dashboards/` is a sanitised snapshot and deliberately does
not match.

    python3 tests/dashboards/lint.py
    python3 tests/dashboards/lint.py -v    # list every offending card

Checks, each one written because something it catches actually shipped:

  C1 templates-resolve   every `template:` a card names is defined in ITS OWN
                         dashboard, expanded transitively.
  C2 no-foreign-options  a card carries no options belonging to a different card
                         type (a `state_content` copied onto a button-card).
  C3 uniform-sizing      no button-card resolves to an `aspect_ratio`, and every
                         one declares `grid_options.rows`. Height then comes from
                         the section grid and is uniform; an aspect ratio makes
                         height follow width, so the same card is a small square
                         at columns 4 and a giant one at columns 12.
  C4 entities-exist      every entity id named anywhere, including inside
                         button-card JS templates, is in the entity registry.
  C5 card-resources      every `custom:` card type has a registered Lovelace
                         resource. A card type with no JavaScript behind it
                         renders an error box and no entity check would notice.
  C6 no-debug-keys       no `_`-prefixed scratch key left on a view by a
                         transform.
  C8 variables-defined   a card's OWN js templates only reference `variables.x`
                         that the card, or a template it uses, actually defines.
                         Clobbering a card's label with one written for a
                         different card leaves every lookup undefined and the
                         card renders a fallback dash - which is what happened
                         to six Home tiles.
  C9 area-coverage       every entity a room's AREA holds is reachable from that
                         room's view - either named outright, or matched by an
                         auto-entities rule for that area and domain. A view
                         built by hand goes stale the moment a bulb is added to
                         the area; on 2026-09-23 that hid two lights in Hallway
                         and one in Corridor, and no other check noticed.
  C10 tiles-self-resolve a Home room tile resolves its room from `variables.area`
                         and names no per-room entity id. A tile that hardcodes
                         its light group renders a dash forever once the group
                         is created, renamed, or first appears - which is what
                         Hallway did.
  C11 rollback-intact    the `home-classic` view carries none of the rebuild's
                         vocabulary - no button-card, no auto-entities. It is
                         the fallback the Mushroom rebuild left in place, and a
                         rollback that has been restyled is not a rollback. The
                         transform that generated the room tiles matched the
                         section by its "Rooms" heading and silently rewrote the
                         classic view's too; nothing else noticed.
  C12 outlets-off-rooms  no room page generates a `device_class: outlet` entity.
                         Sockets are on the Energy tab for monitoring and
                         nothing else; a room page that offers one as a toggle
                         undoes that, and one of them feeds the network gear.
  C13 generated          the sections that list DEVICES - Home rooms, Energy
                         sockets, Security sensors, admin people and the admin
                         Devices view - contain headings, markdown and
                         auto-entities only, never a card that names an entity.
                         A hand-listed card is a dashboard edit per device: the
                         mini rack plug (2026-09-24) needed nine of them and
                         still missed the socket total, and renaming the terrace
                         sensor broke ten more. A missing section fails too, so
                         the check cannot pass by the section being deleted.
                         A card charting only a registry-walking total
                         (GENERATED_TOTALS) is allowed: it needs no edit per device.
  C14 one-room-skeleton  every room page is the same page with its area swapped in.
                         A page edited by hand stops receiving fixes made to the
                         others, and a new area can only be added cheaply if its
                         page is a copy of a known-good one.
  C15 focused-rooms      a room page generates lights, climate, fans, covers,
                         locks and media for its area, and anything else ONLY
                         through the `on_room_page` label (or Magic Areas'
                         automation switches). The kitchen page listed 49
                         entities on 2026-09-25, 46 of them appliance settings
                         nobody opens a room page for.
  C16 string-matchers    an auto-entities rule's `domain` (or any matcher) is a
                         string or a /regex/, never a list. A list matches
                         NOTHING and says nothing: the labelled-extras block
                         shipped that way on 2026-09-25 and no labelled switch
                         ever reached a room page until the cat toilet's did not.
  C17 whole-room-group   a room card that picks its light group out of Magic
                         Areas' lights picks the `_all_lights` one. Magic Areas
                         makes one group per light category as well; once the
                         living room got an `overhead_lights` group (2026-10-07)
                         "last Magic Areas light wins" could hand the room's
                         light button a subset of the room.
  C18 environment-shown  every environmental reading in a room's area -
                         temperature, humidity, light level, CO2, particulates,
                         VOC, pressure - is generated as a tile on its room page,
                         unless labelled `not_on_room_pages` (a raw probe that a
                         resolved sensor already reports). Matched rule by rule,
                         not per domain: on 2026-10-07 the terrace's light level,
                         the corridor's PM2.5 and a bedroom's PM2.5/VOC sat in a
                         domain C9 counted as covered, behind a label rule they
                         could never satisfy, and no page showed them.
  C19 one-per-name       an include rule that gives its tile a fixed `name`
                         matches at most one entity per room. Magic Areas' new
                         `overhead_lights` group (2026-10-07) matched the "All
                         lights" rule beside the real all-lights group, and the
                         living room showed two identical "All lights" tiles.
  C20 single-source-agg  a Magic Areas aggregate that stands in for a room's
                         reading (labelled `on_room_page`) averages exactly ONE
                         sensor. It is a mean of every sensor of its class in the
                         area: a second one - a probe in other air, a fridge
                         thermometer - would silently change the room's number.
                         Then the room needs a resolved template, not an
                         aggregate (review 2026-10-07).
  C21 safety-attention   Home's "Needs attention" section appears for ANY safety
                         alarm (it is gated on `binary_sensor.any_safety_alarm`)
                         and names no leak/smoke/gas/CO sensor by entity id. On
                         2026-10-09 a smoke and CO alarm was installed and the
                         section turned out to know one leak sensor by name and
                         nothing about smoke or CO.
  C22 one-night          no dashboard computes night the pre-v5.12 way, "schedule
                         OR alarm". Since 2026-10-11 the alarm's armed_night IS
                         night; the schedule only moves the alarm. A card still
                         reading the schedule says "Night targets" after the
                         operator switched to day by hand. Nor the current way
                         inline: a card that needs night reads
                         `binary_sensor.lighting_night` (audit 2026-10-20 found two
                         Climate cards carrying their own copy).
  C23 occupancy-shown    every room page opens with a tile for the room's Magic
                         Areas occupancy sensor (`device_class: occupancy`), and
                         tapping it opens the sensor's own details (more-info:
                         which sensors are active, since when, history). Until
                         2026-10-12 it was a small badge in the last, low-priority
                         "Automation" row, with no hint it could be opened.
  C24 rooms-fill-width   a room page has at least two sections, so on a tablet or
                         laptop it fills two columns instead of one 400 px strip
                         with blank margins either side (seen at 820 and 1280 px,
                         2026-10-12).
  C25 (retired 2026-11-13) Home floors were generated twice, for phones and wide
                         screens, and C25 checked the breakpoints met. Each floor is now
                         one three-across grid whose room cards adapt to their own width
                         (C44), so there is no breakpoint left to check.
  C26 dense-columns      the main tabs (Home, Climate, Energy, Security, Appliances) pack
                         their sections densely (`dense_section_placement`) at
                         `max_columns: 3`, which is what 1024 to 1500 px holds. Without
                         dense placement the next section always starts after the
                         previous one, so a tall section beside a short one leaves a hole
                         under the short one; on a laptop or a tablet in landscape a third
                         of Home, Climate and Energy was empty (2026-10-12). The frontend
                         sizes each section in 56 px rows, so dense placement fills the
                         holes with whatever fits.
  C27 room-magic-area    every room with a Home tile has a Magic Areas entry, and that
                         entry's own device sits in the room. The page's Occupancy tile
                         and the tile's "Someone here" both come from it. The config
                         flow leaves the device without an area, so a new room's page
                         rendered empty until it was assigned by hand (Tea Room,
                         2026-10-14).
  C28 silent-safety      Home's Needs attention also opens when a safety sensor has
                         stopped reporting (`sensor.any_safety_sensor_silent` is not
                         `none`), and a card in it names which. The corridor smoke/CO
                         alarm was unavailable for two days and nothing said so: the
                         roll-up rightly ignores an unavailable alarm (2026-10-14).
  C29 one-battery-list   Home's low-battery note opens when `sensor.any_low_battery`
                         names a battery and renders that sensor; no card on the
                         household dashboard computes its own battery list. Until
                         2026-10-20 the card and a binary helper each carried a
                         15 % copy with a `volvo` substring skip while the sensor
                         said 20 % by integration: a leak sensor at 15 % was named
                         by the sensor and hidden on Home.
  C30 attention-gate     every card in Home's Needs attention can actually appear:
                         the section's own gate (a lone OR) carries each card's
                         visibility condition as a branch. Until 2026-10-20 the
                         damp/health card and the purifier filter were gated on
                         their own but left out of the section's gate, so either
                         one alone was never seen (issue #2).
  C31 person-badges      a person badge does not pin a colour: the colour must
                         follow the state (home or away). Until 2026-10-20 all
                         three header badges were `color: green`, home or not
                         (issue #4).
  C32 links-resolve      every in-app link a markdown card builds, a literal
                         `/lovelace/<path>` or a value of a `{% set page = {...} %}`
                         map, names a view of the same dashboard. Home's damp and
                         health list links each room to its page through such a
                         map (issue #3); renaming a view would leave it dead.
  C33 one-tile-per-probe a room's Environment block shows each physical probe in the
                         room once, and every probe that measures the room. Fails on
                         (a) a raw reading from the probe that a resolved room reading
                         (`on_room_page`) names first; (b) a chip temperature
                         (`_device_temperature`); (c) a reading labelled
                         `not_on_room_pages` that is neither (a) nor an appliance's
                         own probe (a device with a climate, fan, ... entity, or a
                         Home Connect appliance) nor a `wall_probe` (a surface probe
                         for the mould model). On 2026-10-22 a kid's room showed
                         its SwitchBot twice and hid the air-quality meter's
                         temperature and humidity, the one reading taken somewhere
                         else in the room.
  C34 home-comfort       Home's Comfort section offers the target the climate
                         automation is using now (night when `binary_sensor.lighting_night`
                         is on, day otherwise) for every room whose automatic-climate
                         switch is on, and that room's air-filter toggle. It walks the
                         `climate_room_` switches and names no room's helper by id.
                         Recorder, 2026-10-15..25: the targets and air-filter toggles
                         were the most-used controls after lights, by all three
                         household accounts, and lived only on room pages and the
                         adults-only Climate tab.
  C35 curation-matches   every key in an Energy `sockets` map is a power sensor the
                         socket generator lists (not Powercalc, on a device with a
                         switch and no climate), and every `outlets` key an outlet
                         switch it lists as unmetered. A key that matches nothing
                         curates nothing and only looks like it does: on 2026-10-31
                         the map still named a vacuum dock that had left the house
                         and a Powercalc sensor the generator never shows.
  C36 graph-numeric      a mini-graph-card that auto-entities generates charts only
                         entities reading a number now. mini-graph-card 0.13 draws
                         nothing until EVERY entity has a numeric point in the window
                         (`renderGraph` waits on each `_history`), so one plug offline
                         for a day keeps the whole graph on its spinner: on 2026-10-31
                         the Energy socket graph never loaded because two removed plugs
                         were still being charted. (That graph was retired on
                         2026-10-31; the Climate graphs carry the same guard.)
  C37 graph-labelled     a mini-graph-card with more than one line shows its legend.
                         With `legend: false` the header carries the FIRST entity's
                         name and every other line is unlabelled: on 2026-10-31 the
                         Energy graph read "All air conditioners" while also drawing
                         the socket total, so the sockets looked like AC load.
  C38 env-tile-names     every Environment tile on a room page is named in at most
                         TILE_NAME_MAX characters, unique within its room. On
                         2026-10-31 a phone render cut most device readings to
                         "PM2.5 Bedroo..." because the tile named itself reading +
                         device. Tiles now show the reading's own name, and a reading
                         that would clash carries a short registry name ("Desk temp.").
  C39 guides-collapsed   on the Climate views a heading is a name, at most HEADING_MAX
                         characters, and a bold status flag carries no rationale clause
                         after it (four words or more after "** — ");
                         and the explanation behind it lives in an (i) that
                         expands: a markdown `<details>` whose `<summary>` is the
                         mdi:information-outline icon, at least one per view. On
                         2026-11-13 the operator asked for the guides out of sight:
                         headings read "Safety — runs even with the master switch
                         off" and status lines carried a sentence of rationale each.
  C40 climate-once       the Climate tab shows a reading once. Fails on (a) a hand-placed
                         card naming an entity a generator on the same tab already
                         renders; (b) a weather forecast (Home's weather card owns it);
                         (c) the alarm's day/night control (Home and Climate - advanced
                         own it); (d) the per-zone Tado heating % graphs (the zone tile
                         already says Heating or Idle). 2026-11-13: the phone render was
                         7,300 px, most of it repeats.
  C41 advanced-compact   Climate - advanced: a switch tile carries no toggle feature
                         (the feature doubles its height; room switches are heading
                         badges); no breaker counter is shown (the Circuit breaker line
                         names a tripped unit); and the page is two sections, house-wide
                         and per-room, so a wide screen fills one row instead of leaving
                         a column empty under the shorter one. 2026-11-13: five rooms of
                         five tiles made the page 3,900 px at 1280.
  C42 energy-once        the Energy tab names each entity once - view badges, heading
                         badges, cards and graph lines together - and draws no
                         statistics-graph (long history lives in Home Assistant's own
                         Energy panel). 2026-11-13: socket load was on screen three times
                         and spot price twice in the first screenful, and a 14-day bar
                         chart of the lights' modelled kWh filled half a desktop.
  C43 appliances-glance  Appliances is a glance. The oven, cooktop and dishwasher are
                         watched, never driven: no program picker, button or action
                         names one (operator, 2026-11-13). The tab names
                         each entity once (no badge row repeating a State card), shows
                         no settings (switch, number, image or connectivity entities -
                         those live on the device's page), and a program's progress or
                         finish time shows only while a program runs (the card carries a
                         visibility condition). 2026-11-13: the least-used tab was
                         3,400 px on a phone, mostly toggles and idle readings.
  C44 floor-reach        Home shows both floors in one house-tabs card: a switch on a phone,
                         side by side with width. Every floor is on exactly one tab, the
                         switch remembers its floor per browser (storage-id), is never hidden
                         and spans two columns. 2026-12-22 (operator picked the one-screen
                         Home); before that each floor was a section of its own.
  C45 fold-rules         a section folds (expander-card) only if its heading carries
                         nothing on the right - no badges, no tap action - because the
                         fold chevron takes that place (operator, 2026-11-13: keep the
                         toggle, info or action rather than the fold). Needs attention
                         may fold but never remembers it (no storage-id): a phone that
                         kept it folded would hide the next smoke or leak alarm.
  C46 quiet-when-idle    lists of mostly-idle things show what is active and say the rest in
                         one line (operator, 2026-11-13): Energy's per-AC cards each carry a
                         numeric_state visibility and an "all off" line stands in for them;
                         the sockets generator lists idle sockets in one summary; Security's
                         sensor generator folds an all-clear room into one line.
  C47 security-glance    the Security tab names each entity once (heading badges included),
                         and the alarm panel's health readings (link, readiness, backup
                         battery, the wall panel's own state) are one summary line; a pill
                         for one shows only when it is abnormal (a visibility condition).
                         2026-11-13: four always-green pills, and the doorbell PIR shown as a
                         heading badge and again as a pill.
  C48 sleeping-on-top    every room page shows its "Sleeping here" toggle as the first card
                         under the Automation heading (above Occupancy), and nowhere else on
                         the page. Operator, 2026-11-27: it pauses the room's AC and presence
                         lighting, so it belongs with the automations, near the top - not in
                         the Climate grid where it first landed.
  C49 room-shortcut      each room badge on Home (entity input_text.room_<person>) opens an
                         existing page, shows only to its one user and only while that person's
                         settled room is a real area, and no person has two badges for one area.
                         Operator, 2026-11-28: a quick launch for the room the phone is in.
  C50 one-player        a physical media device shows as ONE player. Among enabled media
                         players with an area that are neither hidden nor labelled
                         not_on_room_pages, no two share a device; and Home's Now playing
                         lists only players that are playing WITH a title and not hidden.
                         Twins are keyed by area + device name: each integration registers
                         its own device for the same box, so they never share a device id.
                         Operator, 2026-11-30: the living room showed six cards for TV,
                         Shield and Denon (Cast, Android TV Remote, HEOS, Music Assistant
                         twins), and Now playing showed the office Echo's title-less phantom
                         "playing" while the TV twin that knew what was on was labelled out.
  C51 humidity-badge    each room's humidity line (sensor.climate_humidity_line_<room>) is a
                         badge on its room page's Environment heading - the page that shows
                         the room's resolved humidity - like the Lights and Automation states.
                         Every room page has the heading; it carries the Environment tiles'
                         rules as badges that never display, so it shows exactly when the tiles
                         do (a fine room's line is empty). No second "Environment" title. Operator, 2026-12-02: the line moved off the Home room cards,
                         where it looked wrong, to the room pages.
  C52 co2-resolved      a card reads CO2 from the rooms' resolved sensors (sensor.climate_co2_<room>),
                         never by sweeping states.sensor for the carbon_dioxide device class:
                         that also catches each meter's raw entity and the CO2 window detector's
                         two statistics maxima, and named the bedroom four times (2026-12-06).
  C53 air-changes-all   every room the leak meter measures air changes for (input_number.leak_ach_<room>)
                         is shown on a card. Only the living room was, under one tile, and the office's
                         0.15 /h (twice the living room's) was shown nowhere (operator, 2026-12-06).
  C7 compact-layout      the vg_stat family is two lines tall, so it gets
                         `rows: 1` (56px), not `rows: 2` (120px) with half the
                         card empty; `columns` stays on the 6/12/full ladder so
                         rows are even; and a view's `max_columns` is a multiple
                         of its sections' `column_span`, or the leftover column
                         is dead space on every row.
  C54 pictures-shown     Security opens with the entrance picture, then the cameras' pictures:
                         never folded, never conditional, one across. Operator, 2026-12-22:
                         they watch for a child waking up and for who is at the door.
  C55 one-look           every page, admin included, but the rollback view wears the House theme.
  C56 status-line       every room page opens with a "Status" heading whose badges are the room's
                         windows, doors, leak, smoke, CO and gas sensors, found by device class in
                         the area - a new sensor shows by itself. Each one is on exactly one page,
                         coloured by its state, and nothing else rides along (no printer lids, no
                         appliance "problem" flags). Operator, 2026-12-26: "open window, open doors
                         and other type of statuses in room pages".
  C57 wired-door         no card reads the lock's own door contact, which sticks at open: they read
                         binary_sensor.house_front_door, and Security's sensor list leaves the raw
                         one out. Operator, 2026-12-27: the wired sensor wins when they disagree.
"""

import io
import json
import os
import re
import sys

# Overridable so mutate.py can run this exact script against mutated fixtures
# rather than against a re-implementation of it.
STORAGE = os.environ.get("HA_STORAGE", "/usr/share/hassio/homeassistant/.storage")
DASHBOARDS = {"lovelace": "lovelace.lovelace", "admin-panel": "lovelace.admin_panel"}
# CI lints the committed fixtures, which deliberately carry no admin panel (it holds Wi-Fi
# names, firewall rules and VPN routes). Naming the dashboards to lint is explicit: a file
# that is missing for a dashboard still selected is an error, never a silent skip.
if os.environ.get("LINT_DASHBOARDS"):
    _want = os.environ["LINT_DASHBOARDS"].split(",")
    _unknown = [d for d in _want if d not in DASHBOARDS]
    if _unknown:
        raise SystemExit("LINT_DASHBOARDS names unknown dashboard(s): %s" % ", ".join(_unknown))
    DASHBOARDS = {k: v for k, v in DASHBOARDS.items() if k in _want}

# Options that belong to a specific card type and are silently ignored - or worse -
# anywhere else. Extend as they bite.
TILE_ONLY = ("state_content", "features", "features_position", "hide_state",
             "vertical", "state_color")
MUSHROOM_ONLY = ("primary", "secondary", "icon_color", "fill_container",
                 "icon_tap_action", "badge_icon", "badge_color", "multiline_secondary")
FOREIGN = {"custom:button-card": TILE_ONLY + MUSHROOM_ONLY}

# The lookbehind, not \b: "rain-light.webp" in a background URL is a file, not light.webp
# (2026-11-13). Entity ids appear inside button-card JS templates as plain strings, so a text
# scan reaches them; a structural walk over `entity:` keys would not.
ENTITY_RE = re.compile(
    r"(?<![\w./-])(?:sensor|binary_sensor|switch|light|climate|media_player|fan|vacuum|camera|"
    r"alarm_control_panel|person|weather|input_boolean|input_number|input_select|"
    r"input_datetime|input_text|counter|schedule|automation|button|number|select|"
    r"update|remote|lock|image|event|zone|sun)\.[a-z0-9_]+")

# Service names and Jinja/JS concatenation stems the regex cannot tell from ids.
ENTITY_ALLOW = {"button.press", "input_boolean.toggle", "light.turn_off", "light.turn_on", "sun.sun"}

# Domains a room page is expected to account for. `update`, `button`, `select`,
# `number` and `event` are deliberately absent: they are device plumbing, not
# things a room page is judged on.
ROOM_DOMAINS = ("light", "switch", "fan", "climate", "cover", "lock", "vacuum",
                "media_player", "sensor", "binary_sensor")

# Readings that belong to the Energy tab. Putting them on a room page would undo
# the 2026-09-23 consolidation, so C9 does not demand them.
ENERGY_CLASSES = {"energy", "power", "voltage", "current", "power_factor",
                  "apparent_power", "reactive_power", "monetary", "energy_storage"}

# The registry label that suppresses an entity from its room page. It lives in
# Home Assistant rather than in the dashboard on purpose: a curation decision
# about one entity should not be a dashboard edit, and a filter that is generic
# cannot carry exceptions.
ROOM_HIDDEN_LABEL = "not_on_room_pages"

# Room pages (C15): domains shown by default, and the opt-in label for the rest.
ROOM_DEFAULT_DOMAINS = ("light", "climate", "fan", "cover", "lock", "media_player")
ROOM_SHOW_LABEL = "on_room_page"

# Environmental readings a room page shows by default (C18). A sensor of one of
# these classes, in a room's area, is generated as a tile unless it carries
# ROOM_HIDDEN_LABEL. The Zigbee VOC index and the Philips allergen index are unitless and have no device class,
# so they are named by their entity-id suffix instead.
ENV_CLASSES = ("temperature", "humidity", "illuminance", "carbon_dioxide", "carbon_monoxide",
               "pm1", "pm25", "pm10", "volatile_organic_compounds",
               "volatile_organic_compounds_parts", "aqi", "atmospheric_pressure", "pressure",
               "nitrogen_dioxide", "ozone", "sound_pressure")
ENV_ID_RE = re.compile(r"_(voc|allergen)_index$")
# C38: a tile name longer than this is cut off in a two-column grid at 390 px
# (render 2026-10-31: "PM2.5 Bedroo..." - 13 characters and the ellipsis).
TILE_NAME_MAX = 14

# C21: the classes that make the house unsafe, and the sensor that rolls them up.
SAFETY_CLASSES = ("moisture", "smoke", "gas", "carbon_monoxide", "safety")
SILENT_ROLLUP = "sensor.any_safety_sensor_silent"
SAFETY_ROLLUP = "binary_sensor.any_safety_alarm"
# C29: the one list of batteries to replace.
BATTERY_ROLLUP = "sensor.any_low_battery"
BATTERY_LIST_RE = re.compile(r"device_class['\"]?\s*(?:,\s*['\"]eq['\"]\s*,|==)\s*['\"]battery['\"]")
# C22: a template that defines night itself, rather than reading the helper.
NIGHT_HELPER = "binary_sensor.lighting_night"

# Sections that list devices and must therefore be generated (C13):
# (dashboard, view path, first heading of the section, or None for every section).
GENERATED = [
    # Home's two floors share one house-tabs card since 2026-12-22; C44 checks they are generated.
    ("lovelace", "home", "Comfort"),
    ("lovelace", "energy", "Sockets"),
    ("lovelace", "security", "Sensors"),
    ("lovelace", "security", "Cameras"),
    ("lovelace", "climate", "Heating & hot water"),
    # 2026-11-24 (operator): Climate's rooms split by floor and its 24 h charts by quantity, so
    # sections of similar height sit side by side at every width.
    ("lovelace", "climate", "Downstairs"),
    ("lovelace", "climate", "Upstairs"),
    ("lovelace", "climate", "Temperature, 24 h"),
    ("lovelace", "climate", "Humidity, 24 h"),
    ("admin-panel", "system", "Phones & presence"),
    ("admin-panel", "devices", None),
]

# C13: totals a generated section may chart - each is a helper that walks the registry
# itself, so a new device joins it with no edit. A card naming anything else is hand-listed.
GENERATED_TOTALS = {"sensor.socket_power_total"}

# C26: the tabs whose sections are laid out to fill the width, and how many columns that is.
MAIN_TABS = ("home", "climate", "energy", "security", "appliances")
MAIN_COLUMNS = 3

RESOURCE_SLUG = {
    "button-card": "button-card",
    "slider-entity-row": "lovelace-slider-entity-row",
    "mini-media-player": "mini-media-player",
    "mini-graph-card": "mini-graph-card",
    "expander-card": "lovelace-expander-card",
    "simple-thermostat": "simple-thermostat",
    "simple-weather-card": "simple-weather-card",
    "stack-in-card": "stack-in-card",
    "multiple-entity-row": "lovelace-multiple-entity-row",
    "vacuum-card": "vacuum-card",
    "alarmo-card": "alarmo-card",
    "auto-entities": "lovelace-auto-entities",
    # our own cards, one file (2026-12-22): lovelace-dashboards/house-cards.js in /config/www/house
    "house-tabs": "house/house-cards.js",
    "house-light": "house/house-cards.js",
    "house-climate": "house/house-cards.js",
    "house-bars": "house/house-cards.js",
    "house-access": "house/house-cards.js",
}


STATUS_CLASSES = ("window", "door", "opening", "garage_door", "moisture", "smoke", "carbon_monoxide", "gas")
SLEEPING_RE = "/^input_boolean\\.sleeping_/"

def load(name):
    with io.open(os.path.join(STORAGE, name), encoding="utf-8") as fh:
        return json.load(fh)["data"]["config"]


def sec_heading(sec):
    """A section's heading: its first card's, or the title card of an expander it opens with."""
    first = (sec.get("cards") or [{}])[0]
    if first.get("type") == "custom:expander-card":
        return (first.get("title-card") or {}).get("heading")
    # 2026-12-21: a section may open with its total's tile instead of a heading (Energy's
    # Sockets: the tile already names it); the tile's name then stands for the heading.
    if first.get("type") == "tile" and not first.get("heading"):
        return first.get("name")
    return first.get("heading")


def sec_cards(sec):
    """A section's cards, with an expander-card (and the rows inside it) replaced by the cards it folds."""
    out = []
    for c in sec.get("cards") or []:
        for k in (c.get("cards") or [] if c.get("type") == "custom:expander-card" else [c]):
            # a row of cards that shared a line in the section (collapse_all, 2026-11-13)
            out.extend(k.get("cards") or [] if k.get("type") in ("horizontal-stack", "grid") else [k])
    return out


def is_floor_page(view):
    """A floor page (2026-11-13, C44) lists one floor's room tiles; it is not a room page."""
    found = [c for _, c in cards(view) if c.get("type") == "custom:auto-entities" and "floor" in c and "rooms" in c]
    return bool(found) and view.get("path") != "home"


def universal_children():
    """media_player ids named under `children:` of a `platform: universal` block."""
    for path in (os.path.join(STORAGE, "configuration.yaml"),
                 os.path.join(STORAGE, os.pardir, "configuration.yaml")):
        if os.path.exists(path):
            break
    else:
        return []
    out, in_uni, in_kids = [], False, False
    with io.open(path, encoding="utf-8") as fh:
        for line in fh:
            t = line.strip()
            if re.match(r"-?\s*platform:\s*universal\b", t):
                in_uni, in_kids = True, False
            elif re.match(r"-?\s*platform:", t) or re.match(r"^[a-z_]+:", line):
                in_uni = in_kids = False
            elif in_uni and t == "children:":
                in_kids = True
            elif in_kids:
                m = re.match(r"-\s*(media_player\.[a-z0-9_]+)\s*$", t)
                if m:
                    out.append(m.group(1))
                elif t and not t.startswith("#"):
                    in_kids = False
    return out


def registry():
    with io.open(os.path.join(STORAGE, "core.entity_registry"), encoding="utf-8") as fh:
        return {e["entity_id"] for e in json.load(fh)["data"]["entities"]}


def _store(name, key):
    with io.open(os.path.join(STORAGE, name), encoding="utf-8") as fh:
        return json.load(fh)["data"][key]


def area_members():
    """area_id -> the entities a room page is expected to account for.

    Area comes from the entity, or from its device when the entity itself
    carries none - the same fallback auto-entities applies, so the two agree on
    what "in this room" means.
    """
    devices = {d["id"]: d for d in _store("core.device_registry", "devices")}
    out = {}
    for e in _store("core.entity_registry", "entities"):
        if e.get("disabled_by") or e.get("hidden_by") or e.get("entity_category"):
            continue
        labels = e.get("labels") or []
        if ROOM_HIDDEN_LABEL in labels:
            continue
        domain = e["entity_id"].split(".")[0]
        # Since 2026-09-25 a room page is focused (C15): the default domains, plus
        # whatever carries the opt-in label. Nothing else is owed a place on it.
        if domain not in ROOM_DEFAULT_DOMAINS and ROOM_SHOW_LABEL not in labels:
            continue
        if ROOM_SHOW_LABEL not in labels and \
                (e.get("original_device_class") or e.get("device_class")) in ENERGY_CLASSES:
            continue
        area = e.get("area_id") or (devices.get(e.get("device_id")) or {}).get("area_id")
        if not area:
            continue
        out.setdefault(area, set()).add(e["entity_id"])
    return out


def tile_areas():
    """Areas whose Home tile renders: Jinja's area_entities(a) | count > 0.

    area_entities counts an entity in the area, or one without an area whose
    device is there, whatever its domain, category or hidden state.
    """
    devices = {d["id"]: d for d in _store("core.device_registry", "devices")}
    out = set()
    for e in _store("core.entity_registry", "entities"):
        area = e.get("area_id") or (devices.get(e.get("device_id")) or {}).get("area_id")
        if area:
            out.add(area)
    return out


def registry_entities():
    """Every enabled entity with the fields an auto-entities rule can test."""
    devices = {d["id"]: d for d in _store("core.device_registry", "devices")}
    out = []
    for e in _store("core.entity_registry", "entities"):
        if e.get("disabled_by"):
            continue
        out.append(dict(
            entity_id=e["entity_id"], domain=e["entity_id"].split(".")[0],
            area=e.get("area_id") or (devices.get(e.get("device_id")) or {}).get("area_id"),
            labels=e.get("labels") or [], integration=e.get("platform"),
            device_class=e.get("device_class") or e.get("original_device_class"),
            entity_category=e.get("entity_category"), hidden_by=e.get("hidden_by")))
    return out


def socket_universe():
    """(power sensors the Energy socket generator lists, outlets it lists as unmetered).

    The generator's own rule, read from the registry: a power sensor not made by
    Powercalc, on a device with a switch and no climate entity; that device's main
    switch is its shortest switch id. Unmetered outlets are outlet-class switches that
    are no device's main switch.
    """
    ents = [e for e in _store("core.entity_registry", "entities") if not e.get("disabled_by")]
    by_dev = {}
    for e in ents:
        if e.get("device_id"):
            by_dev.setdefault(e["device_id"], []).append(e["entity_id"])
    cls = lambda e: e.get("device_class") or e.get("original_device_class")
    power, mains = set(), set()
    for e in ents:
        if not (e["entity_id"].startswith("sensor.") and cls(e) == "power"
                and e.get("platform") != "powercalc" and e.get("device_id")):
            continue
        sib = by_dev[e["device_id"]]
        sw = [x for x in sib if x.startswith("switch.")]
        if sw and not any(x.startswith("climate.") for x in sib):
            power.add(e["entity_id"])
            mains.add(min(sw, key=len))
    outlets = {e["entity_id"] for e in ents if e["entity_id"].startswith("switch.")
               and cls(e) == "outlet" and e["entity_id"] not in mains}
    return power, outlets


# C33: a device with one of these is an appliance; its own temperature probe
# measures the appliance, not the room. Not `switch`: a presence sensor or a plug
# carries one too (review 2026-10-22). Home Connect devices (the oven) are
# appliances by integration, since they expose no such domain. So is the Solix
# C2000 power station (anker_solix): its temperature is the battery's (2026-11-23).
WALL_PROBE_LABEL = "wall_probe"
APPLIANCE_DOMAINS = ("climate", "fan", "water_heater", "vacuum", "humidifier")
APPLIANCE_INTEGRATIONS = ("home_connect", "anker_solix")
CHIP_TEMP_RE = re.compile(r"_device_temperature$")
TEMPLATE_REF_RE = re.compile(r"""['"](sensor\.[a-z0-9_]+)['"]""")


def probe_keys():
    """entity_id -> the probe (device) it reads, and entity_id -> is it an appliance's."""
    ents = [e for e in _store("core.entity_registry", "entities") if not e.get("disabled_by")]
    doms = {}
    for e in ents:
        if not e.get("entity_category"):
            doms.setdefault(e.get("device_id"), set()).add(e["entity_id"].split(".")[0])
    probe, is_app = {}, {}
    for e in ents:
        did = e.get("device_id")
        probe[e["entity_id"]] = did or e["entity_id"]
        is_app[e["entity_id"]] = (e.get("platform") in APPLIANCE_INTEGRATIONS
                                  or bool(did and doms.get(did, set()) & set(APPLIANCE_DOMAINS)))
    return probe, is_app


def template_sources():
    """Template sensor entity_id -> the sensors its state names, in order of first mention.

    That stands in for read order because every resolved room template here sets its
    sources in priority order before the if-chain that tests them.
    """
    by_entry = {}
    for entry in _store("core.config_entries", "entries"):
        if entry.get("domain") == "template":
            state = (entry.get("options") or {}).get("state")
            if isinstance(state, str):
                by_entry[entry["entry_id"]] = state
    out = {}
    for e in _store("core.entity_registry", "entities"):
        if e.get("platform") == "template" and e.get("config_entry_id") in by_entry:
            seen = []
            for ref in TEMPLATE_REF_RE.findall(by_entry[e["config_entry_id"]]):
                if ref not in seen:
                    seen.append(ref)
            out[e["entity_id"]] = seen
    return out


def _m(pattern, value):
    """auto-entities' matcher for a string: exact, or /regex/ searched."""
    value = "" if value is None else str(value)
    pattern = str(pattern)
    if len(pattern) > 1 and pattern.startswith("/") and pattern.endswith("/"):
        return re.search(pattern[1:-1], value) is not None
    return pattern == value


def rule_matches(rule, ent, area_name_of):
    """Does one include/exclude rule match a registry entity?

    Covers the matchers room pages use. An attribute other than device_class
    cannot be read from the registry, so a rule testing one returns None
    (unknown) rather than guessing - callers decide what unknown means.
    """
    unknown = False
    for k, want in rule.items():
        if k in ("options", "sort"):
            continue
        if k == "domain":
            ok = _m(want, ent["domain"])
        elif k == "area":
            ok = ent["area"] is not None and (_m(want, ent["area"])
                                              or _m(want, area_name_of.get(ent["area"])))
        elif k == "label":
            ok = any(_m(want, l) for l in ent["labels"])
        elif k == "integration":
            ok = _m(want, ent["integration"])
        elif k == "entity_id":
            ok = _m(want, ent["entity_id"])
        elif k in ("entity_category", "hidden_by"):
            ok = ent[k] is not None and _m(want, ent[k])
        elif k == "attributes":
            ok = True
            for ak, av in want.items():
                if ak == "device_class":
                    ok = ok and _m(av, ent["device_class"])
                else:
                    unknown = True
        else:
            unknown = True
            ok = True
        if not ok:
            return False
    return None if unknown else True


def env_rule(rule):
    """Is this the environmental-readings rule (C15 allows it, C18 needs it)?

    Exactly: sensors, selected by a device-class alternation drawn ONLY from
    ENV_CLASSES, or by the VOC-index id suffix. A broader class pattern would
    let the focused room page fill up with power and diagnostic readings again.
    """
    if rule.get("domain") != "sensor" or rule.get("label"):
        return False
    keys = set(rule) - {"domain", "area", "options", "sort"}
    if keys == {"entity_id"}:
        return rule["entity_id"] == "/" + ENV_ID_RE.pattern + "/"
    if keys != {"attributes"} or set(rule["attributes"]) != {"device_class"}:
        return False
    m = re.match(r"^/\^\((.*)\)\$/$", str(rule["attributes"]["device_class"]))
    return bool(m) and all(c in ENV_CLASSES for c in m.group(1).split("|"))


def generators(view):
    """(card, includes, excludes) for each auto-entities card that makes TILES.

    A generator whose own card is a heading only contributes badges, which is
    not a place an operator reads a value from on a phone.
    """
    out = []
    for _, card in cards(view):
        if card.get("type") != "custom:auto-entities":
            continue
        if ((card.get("card") or {}).get("type")) == "heading":
            continue
        f = card.get("filter") or {}
        out.append((card, f.get("include") or [], f.get("exclude") or []))
    return out


def area_names():
    """area_id -> name, for areas on a floor.

    An area with no floor is not a room: `outside` holds the weather station and
    has no page, and demanding one would be a check failing for a wrong reason.
    """
    return {a["id"]: a.get("name") for a in _store("core.area_registry", "areas")
            if a.get("floor_id")}


def generated(view):
    """(area, domain) pairs an auto-entities card on this view populates.

    Only the shape is read, never the matching: what a rule selects is
    auto-entities' business, and re-implementing it here would make the check
    agree with itself rather than with the card.
    """
    pairs = set()
    for _, card in cards(view):
        if card.get("type") != "custom:auto-entities":
            continue
        for rule in ((card.get("filter") or {}).get("include") or []):
            area = rule.get("area")
            dom = rule.get("domain")
            if not area or not dom:
                continue
            for d in (dom if isinstance(dom, list) else [dom]):
                pairs.add((str(area), str(d)))
    return pairs


def resources():
    with io.open(os.path.join(STORAGE, "lovelace_resources"), encoding="utf-8") as fh:
        return " ".join(r["url"] for r in json.load(fh)["data"]["items"])


def own_text(card):
    """A card's own configuration as JSON, without the cards nested inside it."""
    return json.dumps({k: v for k, v in card.items() if k not in ("cards", "card", "sections", "views")})


def cards(node, path="", out=None):
    """Every dict that looks like a card, with the path that located it."""
    if out is None:
        out = []
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            out.append((path, node))
        for k, v in node.items():
            cards(v, "%s/%s" % (path, k), out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            cards(v, "%s/%d" % (path, i), out)
    return out


def template_names(card):
    t = card.get("template")
    if isinstance(t, str):
        return [t]
    if isinstance(t, list):
        return [x for x in t if isinstance(x, str)]
    return []


def resolve(name, lib, seen=None):
    """A template's effective config, parents first. Cycles stop rather than hang."""
    if seen is None:
        seen = set()
    if name in seen or name not in lib:
        return {}
    seen.add(name)
    tpl = lib[name]
    eff = {}
    for parent in template_names(tpl):
        eff.update(resolve(parent, lib, seen))
    for k, v in tpl.items():
        if k != "template":
            eff[k] = v
    return eff


def effective(card, lib):
    eff = {}
    for name in template_names(card):
        eff.update(resolve(name, lib))
    for k, v in card.items():
        if k != "template":
            eff[k] = v
    return eff


# C47: the alarm panel's health readings (Paradox EVO192 via PAI).
SECURITY_HEALTH_RE = r"^(sensor\.evo192_pai_status|sensor\.evo192_system_power_battery|binary_sensor\.\w*_partition_paradox_alarm_ready|alarm_control_panel\.evo192_partition_\w+)$"

# C44: rooms per row in a floor's grid.
FLOOR_COLUMNS = 2

# C3/C7: a card nested in another card's `cards` list is laid out by that card, not the section.
# `/options` is an auto-entities rule: the grid that shows it sizes the card. `/header/card` is
# the view's header, which no section grid lays out (2026-12-22).
NESTED_IN_GRID = re.compile(r"/cards/\d+/cards/\d+$|/filter/include/\d+/options$|/header/card$")

# C39: the views whose guides live behind an (i), and how long a heading may be.
GUIDE_VIEWS = ("climate", "climate-advanced")
HEADING_MAX = 22


def main():
    verbose = "-v" in sys.argv
    reg = registry()
    res = resources()
    fails = []

    def fail(check, msg, detail=None):
        fails.append((check, msg, detail or []))

    for label, fname in DASHBOARDS.items():
        cfg = load(fname)
        lib = cfg.get("button_card_templates", {})
        views = cfg.get("views", [])
        found = cards(views, label)

        # C1 - templates resolve within THIS dashboard
        missing = {}
        for path, card in found:
            for name in template_names(card):
                if name not in lib:
                    missing.setdefault(name, []).append(path)
        if missing:
            fail("C1", "%s: %d template name(s) used by cards are not defined in "
                       "this dashboard's button_card_templates" % (label, len(missing)),
                 ["%-26s %d card(s), e.g. %s" % (n, len(p), p[0]) for n, p in sorted(missing.items())])

        # C2 - no options from a foreign card type
        foreign = []
        for path, card in found:
            for key in FOREIGN.get(card.get("type"), ()):
                if key in card:
                    foreign.append("%s  has %r  (%s)" % (path, key, card.get("entity")))
        if foreign:
            fail("C2", "%s: %d card(s) carry an option from a different card type"
                 % (label, len(foreign)), foreign)

        # C3 - uniform sizing
        ratio, norows = [], []
        for path, card in found:
            if card.get("type") != "custom:button-card":
                continue
            eff = effective(card, lib)
            if eff.get("aspect_ratio"):
                ratio.append("%s  aspect_ratio=%s  (%s)" % (path, eff["aspect_ratio"], card.get("entity")))
            # Only grid-positioned cards. A card nested in a `custom_fields`
            # slot (button-card's power pill, a slider row) is laid out by its
            # parent's grid-template-areas, so grid_options would do nothing -
            # requiring it there would be a check that fails for a wrong reason.
            # Likewise a card inside a grid card: the grid card sizes it (Appliances'
            # kitchen row stays three across even on a phone that way).
            if "/custom_fields/" in path or NESTED_IN_GRID.search(path):
                continue
            if not (card.get("grid_options") or {}).get("rows"):
                norows.append("%s  (%s)" % (path, card.get("entity")))
        if ratio:
            fail("C3", "%s: %d button-card(s) resolve to an aspect_ratio, so height "
                       "follows width and the same card is a different size in every "
                       "column span" % (label, len(ratio)), ratio)
        if norows:
            fail("C3", "%s: %d button-card(s) declare no grid_options.rows, so height "
                       "is content-driven and uneven" % (label, len(norows)), norows)

        # C4 - entities exist. Only the REACHABLE surface: views, plus the
        # templates cards actually reach. A dormant template cannot break a
        # render today, but the moment a card uses it this check must fail -
        # so reachability is computed rather than the template skipped.
        reach, queue = set(), [n for _, c in found for n in template_names(c)]
        for _ in range(len(lib) + 1):
            nxt = []
            for n in queue:
                if n in reach or n not in lib:
                    continue
                reach.add(n)
                nxt.extend(template_names(lib[n]))
            queue = nxt
        blob = json.dumps(views, ensure_ascii=False) + json.dumps(
            {k: lib[k] for k in reach}, ensure_ascii=False)
        ids = set(ENTITY_RE.findall(blob))
        gone = sorted(i for i in ids if i not in reg and i not in ENTITY_ALLOW
                      and not i.endswith("_"))
        if gone:
            fail("C4", "%s: %d entity id(s) named but not in the registry" % (label, len(gone)), gone)

        # C5 - custom card types have a resource
        types = sorted({c.get("type")[7:] for _, c in found
                        if isinstance(c.get("type"), str) and c["type"].startswith("custom:")})
        unbacked = []
        for t in types:
            slug = RESOURCE_SLUG.get(t) or ("lovelace-mushroom" if t.startswith("mushroom-") else None)
            if not slug or slug not in res:
                unbacked.append(t)
        if unbacked:
            fail("C5", "%s: %d custom card type(s) have no registered resource"
                 % (label, len(unbacked)), unbacked)

        # C7 - compact layout. Written after the operator reported dead space
        # on both mobile and laptop: every converted card was rows:2 (120px)
        # carrying ~64px of content, and Home's span-2 sections under a
        # 3-column cap left the third column empty on every row.
        tall, odd = [], []
        for path, card in found:
            if (card.get("type") != "custom:button-card" or "/custom_fields/" in path
                    or NESTED_IN_GRID.search(path)):
                continue
            chain = set()
            queue = list(template_names(card))
            for _ in range(len(lib) + 1):
                nxt = []
                for n in queue:
                    if n in chain or n not in lib:
                        continue
                    chain.add(n)
                    nxt.extend(template_names(lib[n]))
                queue = nxt
            go = card.get("grid_options") or {}
            if "vg_stat" in chain and go.get("rows") != 1:
                tall.append("%s  rows=%r  (%s)" % (path, go.get("rows"), card.get("entity")))
            if go.get("columns") not in (6, 12, "full"):
                odd.append("%s  columns=%r  (%s)" % (path, go.get("columns"), card.get("entity")))
        if tall:
            fail("C7", "%s: %d vg_stat-family card(s) are taller than their content"
                 % (label, len(tall)), tall)
        if odd:
            fail("C7", "%s: %d card(s) sit off the 6/12/full column ladder, so rows "
                       "do not line up" % (label, len(odd)), odd)

        dead = []
        for i, v in enumerate(views):
            secs = v.get("sections") or []
            if not secs:
                continue
            spans = {s.get("column_span", 1) for s in secs}
            mc = v.get("max_columns") or 4
            if len(spans) == 1:
                span = spans.pop()
                if mc % span:
                    dead.append("%s/views/%d %r: max_columns=%d is not a multiple of "
                                "column_span=%d" % (label, i, v.get("title"), mc, span))
        if dead:
            fail("C7", "%s: %d view(s) leave a dead section column" % (label, len(dead)), dead)

        # C8 - a card's own JS may only use variables something defines.
        # Scoped to CARD-level strings on purpose: a template's own JS may
        # reference an optional variable it null-checks (upstream's
        # `custom_s2` does exactly that), and flagging those would be a check
        # failing for a wrong reason.
        undef = []
        for path, card in found:
            if card.get("type") != "custom:button-card":
                continue
            have = set((card.get("variables") or {}).keys())
            for name in template_names(card):
                have |= set((resolve(name, lib).get("variables") or {}).keys())
            own = []
            for k, v in card.items():
                if k in ("variables", "template", "type"):
                    continue
                own.append(json.dumps(v, ensure_ascii=False))
            used = set(re.findall(r"variables\.([A-Za-z_][A-Za-z0-9_]*)", " ".join(own)))
            missing_vars = sorted(used - have)
            if missing_vars:
                undef.append("%s  uses %s  (%s)" % (path, ", ".join(missing_vars), card.get("entity")))
        if undef:
            fail("C8", "%s: %d card(s) reference a variable nothing defines - they "
                       "will render a fallback, not a value" % (label, len(undef)), undef)

        # C10 - a Home room tile resolves its own room.
        # The tile that started this: Hallway's `grp` was "" because the area
        # had no light group when the tile was written. Magic Areas created one
        # the moment a bulb was placed there, and the tile went on rendering a
        # dash - a value frozen at authoring time, in a card whose whole job is
        # to report the present. Naming the AREA instead of the entities is the
        # structural version of the promise docs/self-maintaining-dashboards.md
        # (room tiles) already made: "it starts working by itself the moment a
        # light is added".
        #
        # The room tiles are located by the section they live in, NOT by their
        # template name: `vg_room` is also worn by the six quick-strip tiles and
        # by Energy's Cheapest block, and selecting on the name is what
        # clobbered all seven of them in the compaction pass (C8). The first
        # draft of this check repeated that mistake and reported 19 tiles.
        if label == "lovelace":
            areas = area_names()
            floors = {a["id"]: a.get("floor_id") for a in _store("core.area_registry", "areas")}
            # Since 2026-09-25 the tiles are GENERATED: one auto-entities per floor,
            # whose Jinja reads `floor` and a `rooms` map (area -> name/icon/page/
            # special) out of its own config. The map is structured data on purpose,
            # so this check reads it rather than re-implementing the template.
            gens = []
            for view in views:
                for sec in (view.get("sections") or []):
                    # Found by what it is (an auto-entities carrying `floor` and `rooms`), not by
                    # a heading: since 2026-11-13 each floor is its own section (C44).
                    for i, (_, c) in enumerate(cards(sec)):
                        if c.get("type") == "custom:auto-entities" and "floor" in c and "rooms" in c:
                            gens.append(("%s/%s/rooms/%d" % (label, view.get("path"), i), c))
            if not gens:
                fail("C10", "%s: found no room-tile generator at all - the floor sections "
                            "are gone, and C9/C10 would pass by default" % label)

            tile_area, stale, unknown = {}, [], []
            tpls = {json.dumps((c.get("filter") or {}).get("template")) for _, c in gens}
            if len(tpls) > 1:
                fail("C10", "%s: the %d floor generators run different templates - a fix "
                            "made to one floor silently misses the other" % (label, len(gens)))
            covered = set()
            variants = {}
            for path, gen in gens:
                floor = gen.get("floor")
                covered.add(floor)
                # A floor can be generated once per screen width (2 columns on
                # phones, 4 on wide screens). Every floor must carry the same set
                # of variants, or its rooms vanish at one width only.
                variants.setdefault(floor, set()).add(json.dumps(gen.get("visibility"), sort_keys=True))
                for area, o in sorted((gen.get("rooms") or {}).items()):
                    pinned = sorted(k for k, v in o.items()
                                    if isinstance(v, str) and ENTITY_RE.fullmatch(v))
                    if pinned:
                        stale.append("%s  %s pins %s" % (path, area,
                                                         ", ".join("%s=%s" % (k, o[k]) for k in pinned)))
                    if area not in areas:
                        unknown.append("%s  names area %r, which does not exist" % (path, area))
                    elif floors.get(area) != floor:
                        unknown.append("%s  maps %r, which is not on floor %r" % (path, area, floor))
                    elif o.get("page"):
                        tile_area[area] = o["page"]
            if stale:
                fail("C10", "%s: %d room(s) pin a per-room entity id, so the "
                            "tile freezes at the moment it was written"
                     % (label, len(stale)), stale)
            if unknown:
                fail("C10", "%s: %d room map entr(ies) do not resolve a real area"
                     % (label, len(unknown)), unknown)

            # C9 - every room is reachable, and a styled page accounts for its area.
            # Driven from the AREA REGISTRY. An area with no page in the room map
            # used to be legal, its tile opening Home Assistant's own area page;
            # the operator ruled that page out of place (2026-10-14, Tea Room), so
            # a room that gets a tile must also get a styled page.
            members = area_members()
            # The tile's own filter is area_entities(a) | count > 0 - ANY entity,
            # not just the ones a room page is owed - so mirror that, not members.
            tiled = tile_areas()
            unstyled = sorted(a for a in areas if a in tiled and floors.get(a) in covered
                              and a not in tile_area)
            if unstyled:
                fail("C9", "%s: %d room(s) get a Home tile but no styled page, so the "
                           "tile opens Home Assistant's own area page" % (label, len(unstyled)),
                     unstyled)

            # C27 - a tiled room has a Magic Area, and its device is in the room.
            ma_ids = {e["data"].get("id") for e in _store("core.config_entries", "entries")
                      if e.get("domain") == "magic_areas"}
            ma_dev = {}
            for dv in _store("core.device_registry", "devices"):
                for dom, ident in dv.get("identifiers") or []:
                    if dom == "magic_areas" and ident.startswith("magic_area_device_"):
                        ma_dev[ident[len("magic_area_device_"):]] = dv.get("area_id")
            no_ma = []
            for a in sorted(a for a in areas if a in tiled and floors.get(a) in covered):
                if a not in ma_ids:
                    no_ma.append("%s has no Magic Areas entry" % a)
                elif ma_dev.get(a) != a:
                    no_ma.append("%s: its Magic Areas device is in %r" % (a, ma_dev.get(a)))
            if no_ma:
                fail("C27", "%s: %d room(s) cannot show occupancy - no Magic Area, or "
                            "its device is outside the room" % (label, len(no_ma)), no_ma)
            by_path = {v.get("path"): v for v in views}
            allv = set().union(*variants.values()) if variants else set()
            short = sorted("%s lacks %d screen variant(s)" % (f, len(allv - v))
                           for f, v in variants.items() if v != allv)
            if short:
                fail("C9", "%s: a floor's rooms are generated for fewer screen widths than "
                           "another's, so they disappear at some widths" % label, short)
            roomless = sorted(a for a in areas if a in members and floors.get(a) not in covered)
            if roomless:
                fail("C9", "%s: %d area(s) hold entities on a floor no generator covers, "
                           "so they get no Home tile" % (label, len(roomless)), roomless)

            uncovered, pageless = [], []
            for area, path in sorted(tile_area.items()):
                view = by_path.get(path)
                if view is None:
                    pageless.append("%s -> %r" % (area, path))
                    continue
                pairs = generated(view)
                blob_v = json.dumps(view, ensure_ascii=False)
                rx = [re.compile(d[1:-1]) for a2, d in pairs
                      if a2 in (area, str(areas.get(area))) and d.startswith("/") and d.endswith("/")]
                for eid in sorted(members.get(area, ())):
                    domain = eid.split(".")[0]
                    if (area, domain) in pairs or (str(areas.get(area)), domain) in pairs:
                        continue
                    if any(r.search(domain) for r in rx):
                        continue
                    if eid in blob_v:
                        continue
                    uncovered.append("%-14s %s" % (path, eid))
            if pageless:
                fail("C9", "%s: %d room(s) map to a page that does not exist" % (label, len(pageless)), pageless)
            if uncovered:
                fail("C9", "%s: %d entity/entities sit in an area whose room view "
                           "neither names them nor generates their domain"
                     % (label, len(uncovered)), uncovered)

        # C12 - sockets stay off the room pages.
        # Checked on the dashboard rather than on the registry: "a switch whose
        # device also reports power" catches every AC display-lighting and
        # sound-effect switch too, and a check that fails for the wrong reason
        # is worse than none. The invariant here is exact - once an entity is
        # marked an outlet, no room page may generate it.
        if label == "lovelace":
            unguarded = []
            for view in views:
                if not view.get("subview") or view.get("back_path") != "/lovelace/home":
                    continue
                if view.get("path") == "home-classic" or is_floor_page(view):
                    continue
                for path, card in cards(view, "%s/%s" % (label, view.get("path"))):
                    if card.get("type") != "custom:auto-entities":
                        continue
                    inc = (card.get("filter") or {}).get("include") or []
                    if not any(r.get("domain") == "switch" for r in inc):
                        continue
                    exc = (card.get("filter") or {}).get("exclude") or []
                    if not any((e.get("attributes") or {}).get("device_class") == "outlet"
                               for e in exc):
                        unguarded.append("%s  (%s)" % (path, view.get("path")))
            if unguarded:
                fail("C12", "%s: %d room block(s) generate switches without excluding "
                            "outlets, so a metered socket lands back on a room page"
                     % (label, len(unguarded)), unguarded)

        # C11 - the rollback view is left alone.
        if label == "lovelace":
            classic = [v for v in views if v.get("path") == "home-classic"]
            leaked = []
            for v in classic:
                for path, card in cards(v, "%s/home-classic" % label):
                    t = card.get("type")
                    if t in ("custom:button-card", "custom:auto-entities"):
                        leaked.append("%s  %s  (%s)" % (path, t, card.get("entity")))
            if leaked:
                fail("C11", "%s: %d card(s) of the rebuild's vocabulary have leaked "
                            "into the rollback view" % (label, len(leaked)), leaked)

        # C13 - device lists are generated, not hand-listed.
        for (dash, vpath, heading) in GENERATED:
            if dash != label:
                continue
            view = next((v for v in views if v.get("path") == vpath), None)
            secs = [] if view is None else [
                s for s in (view.get("sections") or [])
                if heading is None or sec_heading(s) == heading]
            if not secs:
                fail("C13", "%s: %s has no %s section - a generated list that is "
                            "missing passes every other check"
                     % (label, vpath, repr(heading) if heading else "any"))
                continue
            listed = []
            for s in secs:
                for i, c in enumerate(sec_cards(s)):
                    t_ = c.get("type")
                    if t_ in ("heading", "markdown"):
                        continue
                    if t_ == "custom:auto-entities" and not c.get("entities"):
                        continue
                    named = [e.get("entity") if isinstance(e, dict) else e
                             for e in c.get("entities") or []] + [c.get("entity")]
                    named = [e for e in named if e]
                    if named and set(named) <= GENERATED_TOTALS:
                        continue
                    listed.append("%s/%s/%s#%d  %s  (%s)" % (label, vpath, heading or "*", i, t_,
                                                            c.get("entity") or c.get("name")))
            if listed:
                fail("C13", "%s: %d hand-listed card(s) in a section the registry could "
                            "generate - every new device is another edit"
                     % (label, len(listed)), listed)

        # C34 - Home's Comfort: every automated room's live target, generated.
        if label == "lovelace":
            home = next((v for v in views if v.get("path") == "home"), {})
            comfort = [s for s in (home.get("sections") or []) if sec_heading(s) == "Comfort"]
            text = json.dumps(comfort)
            named = sorted(i for i in set(ENTITY_RE.findall(text))
                           if re.match(r"input_(number|boolean)\.climate_(target|air_filter|room)_", i)
                           and not i.endswith("_"))
            problems = ["names %s" % i for i in named]
            for need, why in (("climate_room_", "is not driven by the rooms' automatic-climate switches"),
                              (NIGHT_HELPER, "does not read night from %s" % NIGHT_HELPER),
                              ("climate_target_night_", "never offers a night target"),
                              ("climate_target_day_", "never offers a day target"),
                              ("climate_air_filter_", "offers no air-filter toggle"),
                              # 2026-12-22: one row per room - reading, target and switch together.
                              ("custom:house-climate", "does not put each room's reading, target and switch in one row")):
                if need not in text:
                    problems.append(why)
            if not comfort:
                problems = ["home has no Comfort section"]
            if problems:
                fail("C34", "%s: Home's Comfort section is not the generated live targets" % label,
                     problems)

        # C14 / C15 - room pages: one skeleton, and focused.
        if label == "lovelace":
            rooms = [v for v in views if v.get("subview") and v.get("back_path") == "/lovelace/home"
                     and v.get("path") != "home-classic" and not is_floor_page(v)]
            shapes = {}
            unfocused = []
            for v in rooms:
                areas_here = set()
                for _, card in cards(v):
                    for r in ((card.get("filter") or {}).get("include") or []):
                        if r.get("area"):
                            areas_here.add(str(r["area"]))
                        doms = r.get("domain")
                        doms = doms if isinstance(doms, list) else [doms]
                        if not r.get("area") or r.get("label") == ROOM_SHOW_LABEL:
                            continue
                        if r.get("integration") == "magic_areas":
                            continue
                        if env_rule(r):
                            continue
                        if r.get("domain") == "binary_sensor" and (r.get("attributes") or {}).get(
                                "device_class") in STATUS_CLASSES:  # C56: the room's windows and alarms
                            continue
                        # A rule that names its entities by an entity_id pattern asked for them
                        # (C51: the room's humidity line, sensor.climate_humidity_line_<room>).
                        if r.get("entity_id"):
                            continue
                        loose = [d for d in doms if d and d not in ROOM_DEFAULT_DOMAINS]
                        if loose:
                            unfocused.append("%s  generates %s without the %r label"
                                             % (v.get("path"), "/".join(loose), ROOM_SHOW_LABEL))
                body = {k: v[k] for k in v if k not in ("title", "path", "icon")}
                blob = json.dumps(body, sort_keys=True, ensure_ascii=False)
                for a in areas_here:
                    blob = blob.replace('"area": "%s"' % a, '"area": "@AREA"')
                shapes.setdefault(blob, []).append(v.get("path"))
            if len(shapes) > 1:
                groups = sorted(shapes.values(), key=len, reverse=True)
                fail("C14", "%s: room pages come in %d shapes, not one - the odd ones out "
                            "no longer receive fixes made to the rest" % (label, len(shapes)),
                     ["%d page(s): %s" % (len(g), ", ".join(sorted(g))) for g in groups])
            if unfocused:
                fail("C15", "%s: %d room rule(s) pull in entities nobody asked for"
                     % (label, len(unfocused)), sorted(set(unfocused)))

        # C26 - the main tabs pack densely, three columns wide.
        if label == "lovelace":
            short = []
            for v in views:
                if v.get("path") not in MAIN_TABS:
                    continue
                if (v.get("max_columns") or 4) != MAIN_COLUMNS:
                    short.append("%s: max_columns is %s, not %d"
                                 % (v.get("path"), v.get("max_columns"), MAIN_COLUMNS))
                if not v.get("dense_section_placement"):
                    short.append("%s: dense_section_placement is off, so a short section "
                                 "leaves a hole under it" % v.get("path"))
            if short:
                fail("C26", "%s: main tabs leave part of the width empty" % label, short)

        # C24 / C25 - the same page at every width.
        if label == "lovelace":
            narrow = [v.get("path") for v in rooms if len(v.get("sections") or []) < 2]
            if narrow:
                fail("C24", "%s: %d room page(s) are a single section - one narrow column on "
                            "a tablet or laptop" % (label, len(narrow)), sorted(narrow))

        # C18 / C19 - environmental readings reach their room, and a fixed tile
        # name belongs to one entity.
        if label == "lovelace":
            ents = registry_entities()
            area_name_of = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}
            missing_env, doubled = [], []
            for v in rooms:
                gens = generators(v)
                page_areas = set()
                for _, inc, _ in gens:
                    for r in inc:
                        if r.get("area"):
                            page_areas.add(str(r["area"]))
                here = [e for e in ents if e["area"] is not None and
                        (e["area"] in page_areas or area_name_of.get(e["area"]) in page_areas)]
                for e in here:
                    if e["domain"] != "sensor" or e["entity_category"] or e["hidden_by"]:
                        continue
                    if ROOM_HIDDEN_LABEL in e["labels"]:
                        continue
                    if e["device_class"] not in ENV_CLASSES and not ENV_ID_RE.search(e["entity_id"]):
                        continue
                    shown = any(
                        any(rule_matches(r, e, area_name_of) for r in inc)
                        and not any(rule_matches(x, e, area_name_of) for x in exc)
                        for _, inc, exc in gens)
                    if not shown:
                        missing_env.append("%-14s %s (%s)" % (v.get("path"), e["entity_id"],
                                                              e["device_class"] or "no class"))
                for _, inc, exc in gens:
                    for r in inc:
                        name = (r.get("options") or {}).get("name")
                        # A name CONFIG ([{type: entity}, ...]) is resolved per entity;
                        # only a literal string names every tile the rule makes.
                        if not isinstance(name, str) or not name:
                            continue
                        hit = [e["entity_id"] for e in here
                               if rule_matches(r, e, area_name_of) is not False
                               and not any(rule_matches(x, e, area_name_of) for x in exc)]
                        if len(hit) > 1:
                            doubled.append("%-14s %r <- %s" % (v.get("path"), name, ", ".join(sorted(hit))))
            if missing_env:
                fail("C18", "%s: %d environmental reading(s) in a room's area appear on no "
                            "room page" % (label, len(missing_env)), sorted(missing_env))
            if doubled:
                fail("C19", "%s: %d fixed tile name(s) are given to more than one entity"
                     % (label, len(doubled)), sorted(doubled))

            # C33 - each probe in the room once, and every probe that measures the room.
            probe, is_app = probe_keys()
            sources = template_sources()
            by_id = {e["entity_id"]: e for e in ents}
            twice, chip, hidden = [], [], []
            for v in rooms:
                gens = generators(v)
                page_areas = set(str(r["area"]) for _, inc, _ in gens for r in inc if r.get("area"))
                here = [e for e in ents if e["area"] is not None and e["domain"] == "sensor"
                        and (e["area"] in page_areas or area_name_of.get(e["area"]) in page_areas)
                        and not e["entity_category"] and not e["hidden_by"]
                        and (e["device_class"] in ENV_CLASSES or ENV_ID_RE.search(e["entity_id"]))]
                # (area-local) device class -> the probe each resolved reading takes first.
                first = {}
                for e in here:
                    if ROOM_SHOW_LABEL not in e["labels"]:
                        continue
                    if e["integration"] == "magic_areas":
                        srcs = [x["entity_id"] for x in here if x["integration"] != "magic_areas"
                                and x["device_class"] == e["device_class"]]
                    else:
                        srcs = [x for x in sources.get(e["entity_id"], [])
                                if (by_id.get(x) or {}).get("device_class") == e["device_class"]][:1]
                    for x in srcs:
                        first.setdefault(e["device_class"], set()).add(probe.get(x, x))
                for e in here:
                    if ROOM_SHOW_LABEL in e["labels"]:
                        continue
                    dup = probe.get(e["entity_id"]) in first.get(e["device_class"], ())
                    where = "%-14s %s" % (v.get("path"), e["entity_id"])
                    if ROOM_HIDDEN_LABEL in e["labels"]:
                        # A wall probe (label wall_probe, 2026-11-24) measures a surface for the
                        # mould model, not the room: hiding it is the point.
                        if not (dup or is_app.get(e["entity_id"]) or CHIP_TEMP_RE.search(e["entity_id"])
                                or WALL_PROBE_LABEL in e["labels"]):
                            hidden.append(where)
                        continue
                    shown = any(
                        any(rule_matches(r, e, area_name_of) for r in inc)
                        and not any(rule_matches(x, e, area_name_of) for x in exc)
                        for _, inc, exc in gens)
                    if not shown:
                        continue
                    if CHIP_TEMP_RE.search(e["entity_id"]):
                        chip.append(where)
                    elif dup:
                        twice.append(where)
            problems = (["shown twice (its resolved reading already takes this probe): " + x for x in sorted(twice)]
                        + ["a chip temperature, not the room's: " + x for x in sorted(chip)]
                        + ["hidden, but the only reading from this probe: " + x for x in sorted(hidden)])
            if problems:
                fail("C33", "%s: a room's Environment block shows a probe twice, or hides one"
                     % label, problems)

        # C38 - every Environment tile name fits a phone and is unique in its room.
        if label == "lovelace":
            ents = registry_entities()
            raw = {e["entity_id"]: e for e in _store("core.entity_registry", "entities")}
            devs = {d["id"]: d for d in _store("core.device_registry", "devices")}
            area_name_of = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}

            def tile_name(cfg, eid):
                if isinstance(cfg, str):
                    return cfg
                r = raw.get(eid) or {}
                d = devs.get(r.get("device_id")) or {}
                dn = d.get("name_by_user") or d.get("name") or ""
                parts = []
                for p in cfg if isinstance(cfg, list) else [cfg or {"type": "entity"}]:
                    t = (p or {}).get("type")
                    if t == "entity":
                        parts.append(r.get("name") or r.get("original_name") or dn)
                    elif t == "device":
                        parts.append(dn)
                    elif t == "text":
                        parts.append(p.get("text") or "")
                return " ".join(x for x in parts if x)

            long_, same = [], []
            for v in rooms:
                for card, inc, exc in generators(v):
                    if not any(env_rule(r) for r in inc):
                        continue
                    names = {}
                    for e in ents:
                        if e["domain"] != "sensor" or e["entity_category"] or e["hidden_by"]:
                            continue
                        if any(rule_matches(x, e, area_name_of) for x in exc):
                            continue
                        rule = next((r for r in inc if rule_matches(r, e, area_name_of)), None)
                        if rule is None:
                            continue
                        n = tile_name((rule.get("options") or {}).get("name"), e["entity_id"])
                        names.setdefault(n.lower(), []).append(e["entity_id"])
                        if len(n) > TILE_NAME_MAX:
                            long_.append("%-14s %-24r %s" % (v.get("path"), n, e["entity_id"]))
                    for n, ids in names.items():
                        if len(ids) > 1:
                            same.append("%-14s %r <- %s" % (v.get("path"), n, ", ".join(sorted(ids))))
            if long_ or same:
                fail("C38", "%s: Environment tile names run off a phone tile or repeat in a room"
                     % label, ["longer than %d characters: %s" % (TILE_NAME_MAX, x) for x in sorted(long_)]
                     + ["the same name twice: " + x for x in sorted(same)])

        # C23 - the room's occupancy is a tile that opens its details.
        if label == "lovelace":
            ents = registry_entities()
            area_name_of = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}
            no_occ = []
            for v in rooms:
                gens = generators(v)
                page_areas = set()
                for _, inc, _ in gens:
                    for r in inc:
                        if r.get("area"):
                            page_areas.add(str(r["area"]))
                occ = [e for e in ents
                       if e["integration"] == "magic_areas" and e["domain"] == "binary_sensor"
                       and e["device_class"] == "occupancy" and e["area"] is not None
                       and (e["area"] in page_areas or area_name_of.get(e["area"]) in page_areas)]
                for e in occ:
                    ok = False
                    for card, inc, exc in gens:
                        if (card.get("card") or {}).get("type") == "heading":
                            continue
                        for r in inc:
                            o = r.get("options") or {}
                            if (o.get("type") == "tile" and rule_matches(r, e, area_name_of) is not False
                                    and (o.get("tap_action") or {}).get("action") == "more-info"
                                    and not any(rule_matches(x, e, area_name_of) for x in exc)):
                                ok = True
                    if not ok:
                        no_occ.append("%-14s %s" % (v.get("path"), e["entity_id"]))
            if no_occ:
                fail("C23", "%s: %d room(s) show no occupancy tile that opens its details"
                     % (label, len(no_occ)), sorted(no_occ))

        # C20 - a labelled Magic Areas aggregate has exactly one member.
        # Magic Areas leaves out diagnostic entities (a sensor's own chip temperature)
        # only where its `ignore_diagnostic_entities` is on; unset counts them, to be safe.
        if label == "lovelace":
            ents = registry_entities()
            skips_diag = {e["data"].get("id") for e in _store("core.config_entries", "entries")
                          if e.get("domain") == "magic_areas"
                          and (e.get("options") or {}).get("ignore_diagnostic_entities")}
            # ...and never an entity listed in the area's `exclude_entities` (2026-11-30: the
            # water-session humidity helpers sit on the room sensor's device).
            excluded = {e["data"].get("id"): set((e.get("options") or {}).get("exclude_entities") or [])
                        for e in _store("core.config_entries", "entries") if e.get("domain") == "magic_areas"}
            multi = []
            for a in ents:
                if a["integration"] != "magic_areas" or ROOM_SHOW_LABEL not in a["labels"]:
                    continue
                if a["domain"] != "sensor" or "_aggregate_" not in a["entity_id"]:
                    continue
                members = [e["entity_id"] for e in ents
                           if e["domain"] == "sensor" and e["integration"] != "magic_areas"
                           and e["area"] == a["area"] and e["device_class"] == a["device_class"]
                           and not (e["entity_category"] == "diagnostic" and e["area"] in skips_diag)
                           and e["entity_id"] not in excluded.get(e["area"], set())]
                if len(members) != 1:
                    multi.append("%s averages %d: %s" % (a["entity_id"], len(members), ", ".join(sorted(members))))
            if multi:
                fail("C20", "%s: %d room reading(s) are a Magic Areas mean of other than one sensor"
                     % (label, len(multi)), sorted(multi))

        # C21 - Needs attention covers every safety alarm, by class, not by name.
        if label == "lovelace":
            home = next((v for v in views if v.get("path") == "home"), {})
            na = [sec for sec in (home.get("sections") or []) if sec_heading(sec) == "Needs attention"]
            safety_ids = {e["entity_id"] for e in registry_entities()
                          if e["domain"] == "binary_sensor" and e["device_class"] in SAFETY_CLASSES}
            problems = []
            if not na:
                problems.append("home has no 'Needs attention' section")
            for sec in na:
                # Structure, not a substring (review 2026-10-09 F7): the section must be
                # visible when the roll-up is ON on its own - a top-level condition, or a
                # branch of a top-level OR. An AND, or the wrong state, hides a lone fire.
                vis = sec.get("visibility") or []
                want = {"condition": "state", "entity": SAFETY_ROLLUP, "state": "on"}
                branches = [c for c in vis if c == want] + [
                    b for c in vis if c.get("condition") == "or" and len(vis) == 1
                    for b in (c.get("conditions") or []) if b == want]
                if not branches:
                    problems.append("the section is not shown whenever %s is on by itself "
                                    "(need it as the sole condition or a branch of a lone OR)"
                                    % SAFETY_ROLLUP)
                for path, card in cards([sec], "home/needs-attention"):
                    named = card.get("entity")
                    if named in safety_ids:
                        problems.append("%s hand-lists %s" % (path, named))
            if problems:
                fail("C21", "%s: Needs attention would miss a safety alarm" % label, problems)

            # C28 - a safety sensor that stopped reporting is said, and named.
            silent = []
            for sec in na:
                vis = sec.get("visibility") or []
                quiet = {"condition": "state", "entity": SILENT_ROLLUP,
                         "state_not": ["none", "unavailable", "unknown"]}
                shown = [c for c in vis if c == quiet] + [
                    b for c in vis if c.get("condition") == "or" and len(vis) == 1
                    for b in (c.get("conditions") or []) if b == quiet]
                if not shown:
                    silent.append("the section is not shown while %s names a sensor" % SILENT_ROLLUP)
                if SILENT_ROLLUP not in json.dumps(sec.get("cards") or []):
                    silent.append("no card in the section says which sensor is silent")
            if silent:
                fail("C28", "%s: a dead safety sensor would go unmentioned" % label, silent)

            # C30 - nothing in Needs attention is gated out by the section itself.
            ungated = []
            for sec in na:
                vis = sec.get("visibility") or []
                branches = [b for c in vis if c.get("condition") == "or" and len(vis) == 1
                            for b in (c.get("conditions") or [])]
                if not branches:
                    ungated.append("the section has no lone-OR gate to check against")
                    continue
                for i, c in enumerate(sec_cards(sec)):
                    cv = c.get("visibility")
                    # A heading that only shows on wide screens hides no alarm (2026-12-22).
                    if not cv or (c.get("type") == "heading" and all(x.get("condition") == "screen" for x in cv)):
                        continue
                    if len(cv) != 1 or cv[0] not in branches:
                        ungated.append("card %d (%s) is shown on %s, which the section gate lacks"
                                       % (i, c.get("type"), json.dumps(cv)))
            if ungated:
                fail("C30", "%s: a Needs attention card can never appear" % label, ungated)

            # C29 - one list of low batteries, said on Home.
            bat = []
            low = {"condition": "state", "entity": BATTERY_ROLLUP,
                   "state_not": ["none", "unavailable", "unknown"]}
            for sec in na:
                vis = sec.get("visibility") or []
                shown = [c for c in vis if c == low] + [
                    b for c in vis if c.get("condition") == "or" and len(vis) == 1
                    for b in (c.get("conditions") or []) if b == low]
                if not shown:
                    bat.append("the section is not shown while %s names a battery" % BATTERY_ROLLUP)
                said = [c for _p, c in cards(sec.get("cards") or [])
                        if BATTERY_ROLLUP in json.dumps(c) and low in (c.get("visibility") or [])]
                if not said:
                    bat.append("no card in the section, shown on the same condition, renders %s"
                               % BATTERY_ROLLUP)
            for path, card in found:
                text = own_text(card)
                if card.get("type") != "custom:auto-entities" and (
                        BATTERY_LIST_RE.search(text)
                        or ("states.sensor" in text and "battery" in text.lower())):
                    bat.append("%s computes its own battery list" % path)
            if bat:
                fail("C29", "%s: the low-battery note and the roll-up can disagree" % label, bat)

        # C35 - socket and outlet curation names something the generator lists.
        s_power, s_outlets = socket_universe()
        dead = []
        for path, card in found:
            for key, universe in (("sockets", s_power), ("outlets", s_outlets)):
                for k in sorted(card.get(key) or {}):
                    if k not in universe:
                        dead.append("%s %s[%s] is not a %s the generator lists"
                                    % (path, key, k, "metered socket" if key == "sockets"
                                       else "unmetered outlet"))
        if dead:
            fail("C35", "%s: socket curation names a device the Energy tab does not show"
                 % label, dead)

        # C36 - a generated graph charts only entities that read a number.
        spin = [path for path, card in found
                if card.get("type") == "custom:auto-entities"
                and (card.get("card") or {}).get("type") == "custom:mini-graph-card"
                and "template" in (card.get("filter") or {})
                and not re.search(r"is_number\(states\(", card["filter"]["template"])]
        if spin:
            fail("C36", "%s: a generated graph can chart an entity with no history, "
                        "which keeps the whole card loading" % label, spin)

        # C37 - a graph with several lines says which line is which.
        mute = [path for path, card in found
                if card.get("type") == "custom:mini-graph-card"
                and len(card.get("entities") or []) > 1
                and (card.get("show") or {}).get("legend") is False]
        if mute:
            fail("C37", "%s: a graph draws several lines with the legend off, so the "
                        "header names only the first" % label, mute)

        # C39 - Climate guides sit behind an (i), headings are names.
        guide_views = [v for v in views if v.get("path") in GUIDE_VIEWS]
        loud = []
        for v in guide_views:
            vc = cards(v, "%s/%s" % (label, v.get("path")))
            infos = 0
            for path, card in vc:
                if card.get("type") == "heading" and len(card.get("heading", "")) > HEADING_MAX:
                    loud.append("%s heading %r is longer than %d" % (path, card["heading"], HEADING_MAX))
                text = card.get("content") if card.get("type") == "markdown" else None
                if not isinstance(text, str):
                    continue
                for blk in re.findall(r"<details>(.*?)</details>", text, re.S):
                    m = re.match(r"\s*<summary>(.*?)</summary>", blk, re.S)
                    if not m or "mdi:information-outline" not in m.group(1):
                        loud.append("%s has a <details> whose summary is not the (i) icon" % path)
                    else:
                        infos += 1
                # A status flag states the fault; its rationale is a clause after it,
                # "**Not responding: X** - comfort throttled, safety still running".
                shown = re.sub(r"<details>.*?</details>", "", text, flags=re.S)
                # Quotes and brackets end a run: "**Away** - safety band only' if away"
                # is a Jinja string literal stating a state, not prose.
                for m in re.finditer(r"\*\* [\u2014-] ((?:[^\s{<*'\"()]+ ){3,}[^\s{<*'\"()]+)", shown):
                    loud.append("%s explains a flag on screen: %r" % (path, m.group(1)[:50]))
                if text.count("<details>") != text.count("</details>"):
                    loud.append("%s has an unclosed <details>" % path)
            if not infos:
                loud.append("%s/%s has no (i) guide at all" % (label, v.get("path")))
        if guide_views and loud:
            fail("C39", "%s: a Climate heading or status flag explains itself, or a guide is not behind its (i)" % label, loud)

        # C40 - the Climate tab shows a reading once.
        clim = [v for v in views if v.get("path") == "climate"]
        if clim:
            v = clim[0]
            ents = registry_entities()
            area_name_of = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}
            by_id = {e["entity_id"]: e for e in ents}
            gens = generators(v)
            floored = area_names()
            again = []
            for path, card in cards(v, "%s/climate" % label):
                eid = card.get("entity")
                if card.get("type") == "custom:auto-entities" or not isinstance(eid, str):
                    pass
                elif eid in by_id and any(
                        any(rule_matches(r, by_id[eid], area_name_of) for r in inc)
                        and not any(rule_matches(x, by_id[eid], area_name_of) for x in exc)
                        for _, inc, exc in gens):
                    again.append("%s %s is also generated on this tab" % (path, eid))
                elif (eid in by_id and "on_room_page" in by_id[eid]["labels"]
                        and by_id[eid]["area"] in floored
                        and by_id[eid]["device_class"] in ("temperature", "humidity")):
                    # The Temperature and Humidity sections are Jinja generators whose
                    # contract is exactly this: every on_room_page reading of the class.
                    again.append("%s %s is also in the %s section" % (path, eid, by_id[eid]["device_class"]))
                feats = [f.get("type") for f in card.get("features") or [] if isinstance(f, dict)]
                if any(f in ("temperature-forecast", "precipitation-forecast") for f in feats):
                    again.append("%s carries a weather forecast" % path)
                if str(eid).startswith("alarm_control_panel."):
                    again.append("%s is the alarm's day/night control" % path)
                if card.get("type") == "custom:auto-entities":
                    for r in ((card.get("filter") or {}).get("include") or []):
                        if r.get("integration") == "tado" and "_heating" in str(r.get("entity_id", "")):
                            again.append("%s generates the Tado zone heating %% graphs" % path)
            # (e) one entity, one place: a heading badge and a card for the same entity repeat
            # each other (2026-11-13: the Auto badge and the big Automatic climate toggle).
            seen = {}
            for path, card in cards(v, "%s/climate" % label):
                if card.get("type") == "custom:auto-entities":
                    continue
                eid = card.get("entity")
                if isinstance(eid, str) and "." in eid and eid != "this.entity_id":
                    seen.setdefault(eid, []).append(path)
            again += ["%s appears %d times: %s" % (e, len(p_), ", ".join(p_))
                      for e, p_ in sorted(seen.items()) if len(p_) > 1]
            if again:
                fail("C40", "%s: the Climate tab repeats a reading shown elsewhere" % label, again)

        # C41 - Climate - advanced stays compact.
        adv = [v for v in views if v.get("path") == "climate-advanced"]
        if adv:
            bulky = []
            for path, card in cards(adv[0], "%s/climate-advanced" % label):
                eid = str(card.get("entity", ""))
                feats = [f.get("type") for f in card.get("features") or [] if isinstance(f, dict)]
                if eid.startswith("input_boolean.") and "toggle" in feats:
                    bulky.append("%s %s doubles its height with a toggle feature" % (path, eid))
                if eid.startswith("counter."):
                    bulky.append("%s shows breaker counter %s" % (path, eid))
            n = len(adv[0].get("sections") or [])
            if n != 2:
                bulky.append("climate-advanced has %d sections, not 2" % n)
            if bulky:
                fail("C41", "%s: Climate - advanced is longer than it needs to be" % label, bulky)

        # C42 - the Energy tab names each entity once.
        en = [v for v in views if v.get("path") == "energy"]
        if en:
            seen, twice = {}, []
            for path, card in cards(en[0], "%s/energy" % label):
                if card.get("type") == "statistics-graph":
                    twice.append("%s is a statistics-graph" % path)
                if card.get("type") == "custom:auto-entities":
                    continue
                ids = [card.get("entity")] + [x.get("entity") if isinstance(x, dict) else x
                                              for x in card.get("entities") or []]
                for eid in {i for i in ids if isinstance(i, str) and "." in i}:
                    seen.setdefault(eid, []).append(path)
            twice += ["%s appears %d times: %s" % (e, len(p), ", ".join(p))
                      for e, p in sorted(seen.items()) if len(p) > 1]
            if twice:
                fail("C42", "%s: the Energy tab repeats itself" % label, twice)

        # C43 - Appliances is a glance, not a settings page.
        ap = [v for v in views if v.get("path") == "appliances"]
        if ap:
            seen, busy = {}, []
            for path, card in cards(ap[0], "%s/appliances" % label):
                eid = card.get("entity")
                if not isinstance(eid, str):
                    continue
                seen.setdefault(eid, []).append(path)
                dom = eid.split(".")[0]
                if dom in ("switch", "number", "image") or eid.endswith("_connectivity"):
                    busy.append("%s shows setting %s" % (path, eid))
                if re.search(r"_program_(progress|finish_time)$", eid) and not card.get("visibility"):
                    busy.append("%s shows %s while nothing runs" % (path, eid))
            # The kitchen appliances are watched, never driven from here (operator,
            # 2026-11-13): no program picker, no button, no action naming one.
            for path, card in cards(ap[0], "%s/appliances" % label):
                blob = own_text(card)
                # As a card's entity or an action's target; reading a program's name is fine.
                if re.search(r'"(entity|entity_id)": "(select|button)\.[a-z0-9_]*_(oven|cooktop|dishwasher)_', blob):
                    busy.append("%s controls a kitchen appliance" % path)
            busy += ["%s appears %d times: %s" % (e, len(p), ", ".join(p))
                     for e, p in sorted(seen.items()) if len(p) > 1]
            if busy:
                fail("C43", "%s: Appliances is busier than a glance" % label, busy)

        # C44 - every floor is reachable: both in one house-tabs card, side by side given width.
        homes = [v for v in views if v.get("path") == "home"]
        if label == "lovelace" and homes:
            home, far = homes[0], []
            is_gen = lambda c: c.get("type") == "custom:auto-entities" and "floor" in c and "rooms" in c
            tabs = [(i, c) for i, sec in enumerate(home.get("sections") or []) for c in sec.get("cards") or []
                    if c.get("type") == "custom:house-tabs"]
            shown = [c.get("floor") for _, t in tabs for c in t.get("cards") or [] if is_gen(c)]
            every = [c.get("floor") for _, c in cards(home) if is_gen(c)]
            if len(tabs) != 1:
                far.append("home has %d floor switches, not one" % len(tabs))
            for f in sorted({x["floor_id"] for x in _store("core.floor_registry", "floors")} & set(floors.values())):
                if shown.count(f) != 1:
                    far.append("floor %s is on %d tabs, not one" % (f, shown.count(f)))
            if len(every) != len(shown):
                far.append("a floor's rooms are also listed outside the switch")
            for i, t in tabs:
                if not t.get("storage-id"):
                    far.append("the floor switch has no storage-id, so a phone forgets its floor")
                if t.get("visibility"):
                    far.append("the floor switch can be hidden")
                if home["sections"][i].get("column_span") != 2:
                    far.append("the floor switch is one column wide, so a tablet stacks the floors")
                for g in t.get("cards") or []:
                    if (g.get("card") or {}).get("columns") != FLOOR_COLUMNS:
                        far.append("floor %s lays rooms %s across, not %d"
                                   % (g.get("floor"), (g.get("card") or {}).get("columns"), FLOOR_COLUMNS))
            if far:
                fail("C44", "%s: a floor's rooms are out of reach" % label, far)

        # C54 - the pictures. Operator, 2026-12-22: the family watches the bedroom camera to see a
        # child wake up, and reads who is at the door off the entrance picture. So both sections lead
        # Security, always open, one picture across a phone.
        sec_view = next((v for v in views if v.get("path") == "security"), None)
        if label == "lovelace" and sec_view is not None:
            blind, lead = [], (sec_view.get("sections") or [])[:2]
            if len(lead) < 2:
                blind.append("security has fewer than two sections")
            else:
                door = [c for c in lead[0].get("cards") or [] if c.get("type") == "picture-entity"
                        and str(c.get("entity", "")).startswith("image.")]
                gen = [c for c in lead[1].get("cards") or [] if c.get("type") == "custom:auto-entities"
                       and "states.camera" in (c.get("filter") or {}).get("template", "")]
                if not door:
                    blind.append("the first section does not show the entrance picture")
                if not gen:
                    blind.append("the second section does not show the cameras (folded away counts as not shown)")
                for g in gen:
                    if (g.get("card") or {}).get("columns") != 1:
                        blind.append("the cameras are %s across, too small on a phone" % (g.get("card") or {}).get("columns"))
                    if "picture-entity" not in g["filter"]["template"]:
                        blind.append("the cameras are listed without their pictures")
                blind += ["%s is only shown sometimes" % n for n, c in
                          [("section", x) for x in lead] + [("a picture", x) for x in door + gen] if c.get("visibility")]
            if blind:
                fail("C54", "%s: a camera picture is not on show" % label, blind)

        # C55 - one look: every page wears the House theme, except the rollback view. The admin
        # dashboard too: until 2026-12-22 the rule skipped it, and it stayed in the old look.
        if label in ("lovelace", "admin-panel"):
            bare = [v.get("path") for v in views if v.get("path") != "home-classic" and v.get("theme") != "House"]
            if bare:
                fail("C55", "%s: %d page(s) do not wear the House theme" % (label, len(bare)), bare)

        # C45 - fold only what has nothing on the right; Needs attention never stays folded.
        folds = []
        for v in views:
            for _, c in cards(v, "%s/%s" % (label, v.get("path"))):
                if c.get("type") != "custom:expander-card":
                    continue
                t = c.get("title-card") or {}
                if t.get("badges") or t.get("tap_action"):
                    folds.append("%s/%s: %r folds, hiding what its heading carries on the right"
                                 % (label, v.get("path"), t.get("heading")))
                if t.get("heading") == "Needs attention" and c.get("storage-id"):
                    folds.append("%s/%s: Needs attention remembers being folded" % (label, v.get("path")))
        if folds:
            fail("C45", "%s: a fold hides something it should not" % label, folds)

        # C46 - mostly-idle lists show what is active and summarise the rest.
        quiet = []
        en_v = next((v for v in views if v.get("path") == "energy"), None)
        if en_v is not None:
            acs = [c for _, c in cards(en_v) if str(c.get("entity", "")).startswith("sensor.climate_ac_power_")]
            for c in acs:
                if not any(x.get("condition") == "numeric_state" for x in c.get("visibility") or []):
                    quiet.append("energy: %s shows while the unit is off" % c["entity"])
            if acs and not any(c.get("type") == "markdown" and "off" in c.get("content", "")
                               and c.get("visibility") for _, c in cards(en_v)):
                quiet.append("energy: nothing says the air conditioners are all off")
            gens = [c for _, c in cards(en_v) if c.get("sockets")]
            if gens and not any("idle" in (g.get("filter") or {}).get("template", "") for g in gens):
                quiet.append("energy: the sockets generator lists idle sockets one card each")
        sec_v = next((v for v in views if v.get("path") == "security"), None)
        if sec_v is not None:
            sg = [c for _, c in cards(sec_v) if c.get("type") == "custom:auto-entities"
                  and "word" in (c.get("filter") or {}).get("template", "")]
            if sg and not any("All clear" in (g.get("filter") or {}).get("template", "") for g in sg):
                quiet.append("security: an all-clear room still lists every sensor")
        if quiet:
            fail("C46", "%s: an idle list spends a card per idle thing" % label, quiet)

        # C47 - Security: each entity once; alarm health is a line, pills only when abnormal.
        sv = next((v for v in views if v.get("path") == "security"), None)
        if sv is not None:
            loud, seen = [], {}
            for path, card in cards(sv, "%s/security" % label):
                if card.get("type") == "custom:auto-entities":
                    continue
                eid = card.get("entity")
                if isinstance(eid, str) and "." in eid and eid != "this.entity_id":
                    seen.setdefault(eid, []).append(path)
                if (re.match(SECURITY_HEALTH_RE, str(eid)) and card.get("type") != "heading"
                        and not card.get("visibility")):
                    loud.append("%s shows %s whether or not it is abnormal" % (path, eid))
            loud += ["%s appears %d times: %s" % (e, len(p_), ", ".join(p_))
                     for e, p_ in sorted(seen.items()) if len(p_) > 1]
            if loud:
                fail("C47", "%s: Security repeats itself or shows normal health as a card" % label, loud)

        # C48 - "Sleeping here" sits on top of each room page, once.
        if label == "lovelace":
            misplaced = []
            for v in views:
                if not (v.get("subview") and v.get("back_path") == "/lovelace/home"
                        and v.get("path") != "home-classic" and not is_floor_page(v)):
                    continue
                first = ((v.get("sections") or [{}])[0].get("cards") or [])
                if first and (first[0].get("card") or {}).get("heading") == "Status":  # C56 owns it
                    first = first[1:]
                heading = first[0].get("card", {}).get("heading") if first else None
                second = first[1] if len(first) > 1 else {}
                inc = (second.get("filter") or {}).get("include") or []
                top_ok = (heading == "Automation" and len(inc) == 1
                          and inc[0].get("domain") == "input_boolean"
                          and inc[0].get("entity_id") == SLEEPING_RE)
                if not top_ok:
                    misplaced.append("%s: the card under Automation is not the Sleeping here tile" % v.get("path"))
                for path, card in cards(v, v.get("path")):
                    if card is second:
                        continue
                    f = card.get("filter") or {}
                    for r in f.get("include") or []:
                        dom = r.get("domain")
                        if dom == "input_boolean" and r.get("entity_id") != SLEEPING_RE and not any(
                                x.get("entity_id") == SLEEPING_RE for x in f.get("exclude") or []):
                            misplaced.append("%s: %s can show a sleeping toggle a second time" % (v.get("path"), path))
            if misplaced:
                fail("C48", "%s: a room's Sleeping here is not on top, or shows twice" % label, misplaced)

        # C56 - each room page opens with the room's windows, doors and alarms.
        if label == "lovelace":
            bad, shown_on = [], {}
            names_ = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}
            status = [e for e in registry_entities() if e["domain"] == "binary_sensor" and e["area"]
                      and e["device_class"] in STATUS_CLASSES and not e["hidden_by"]
                      and not e["entity_category"] and "not_on_room_pages" not in e["labels"]]
            rooms_ = [v for v in views if v.get("subview") and v.get("back_path") == "/lovelace/home"
                      and v.get("path") != "home-classic" and not is_floor_page(v)]
            for v in rooms_:
                top = (((v.get("sections") or [{}])[0].get("cards") or [{}])[0])
                if (top.get("card") or {}).get("heading") != "Status" or top.get("card_param") != "badges":
                    bad.append("%s: does not open with the Status heading" % v.get("path"))
                    continue
                f = top.get("filter") or {}
                for r in f.get("include") or []:
                    if (r.get("attributes") or {}).get("device_class") not in STATUS_CLASSES:
                        bad.append("%s: a Status rule is not one status class: %r" % (v.get("path"), r))
                    if (r.get("options") or {}).get("color") != "state":
                        bad.append("%s: a Status badge does not change colour with its state" % v.get("path"))
                for e in status:
                    if any(rule_matches(r, e, names_) for r in f.get("include") or []) and not any(
                            rule_matches(r, e, names_) for r in f.get("exclude") or []):
                        shown_on.setdefault(e["entity_id"], []).append(v.get("path"))
            on_page = {(r.get("area")) for v in rooms_ for _, c in cards(v)
                       for r in ((c.get("filter") or {}).get("include") or [])}
            for e in status:
                n = shown_on.get(e["entity_id"], [])
                if e["area"] in on_page and len(n) != 1:
                    bad.append("%s: on %d room pages' Status %s" % (e["entity_id"], len(n), n))
            if bad:
                fail("C56", "%s: a room page does not show its windows, doors and alarms" % label, bad)

        # C57 - the front door is the wired contact.
        if label == "lovelace":
            raw_ = "binary_sensor.lock_ultra_max_7b06"
            reads = sorted({v.get("path") for v in views for _, c in cards(v)
                            for x in [c] + list(c.get("badges") or []) if x.get("entity") == raw_})
            lists = [c for v in views for _, c in cards(v) if "'garage_door': 'Garage door'" in str(
                (c.get("filter") or {}).get("template"))]
            reads += ["Security's sensor list" for c in lists if raw_ not in (c.get("exclude") or [])]
            if reads:
                fail("C57", "%s: the front door is read from the lock's own contact" % label, reads)

        # C49 - room shortcut badges on Home: a real page, one user, a real area, once each.
        if label == "lovelace":
            room_names = set(area_names().values())
            paths_ = {v.get("path") for v in views}
            bad, seen_ = [], set()
            for v in views:
                for b in v.get("badges") or []:
                    eid = b.get("entity") or ""
                    if not eid.startswith("input_text.room_"):
                        continue
                    nav = (b.get("tap_action") or {}).get("navigation_path") or ""
                    vis = b.get("visibility") or []
                    users = [c for c in vis if c.get("condition") == "user"]
                    st = [c for c in vis if c.get("condition") == "state" and c.get("entity") == eid]
                    where = "%s badge %s" % (v.get("path"), b.get("name"))
                    if v.get("path") != "home":
                        bad.append("%s: room badges belong on Home" % where)
                    if not nav.startswith("/lovelace/") or nav[len("/lovelace/"):] not in paths_:
                        bad.append("%s: opens %r, not a page" % (where, nav))
                    if len(users) != 1 or len(users[0].get("users") or []) != 1:
                        bad.append("%s: not limited to exactly one user" % where)
                    if len(st) != 1 or st[0].get("state") not in room_names:
                        bad.append("%s: not tied to one real area of its own helper" % where)
                    else:
                        key = (eid, st[0]["state"])
                        if key in seen_:
                            bad.append("%s: a second badge for %s" % (where, key[1]))
                        seen_.add(key)
            if bad:
                fail("C49", "%s: a room shortcut badge is wrong" % label, bad)

        # C50 - one player per physical media device; Now playing shows real playback only.
        if label == "lovelace":
            devs_ = {d["id"]: d for d in _store("core.device_registry", "devices")}
            per_dev, twins = {}, []
            for e in _store("core.entity_registry", "entities"):
                eid = e["entity_id"]
                if not eid.startswith("media_player.") or e.get("disabled_by") or e.get("hidden_by"):
                    continue
                if ROOM_HIDDEN_LABEL in (e.get("labels") or []) or not e.get("device_id"):
                    continue
                dv = devs_.get(e["device_id"]) or {}
                area_ = e.get("area_id") or dv.get("area_id")
                if not area_:
                    continue
                # Every integration registers its own device for the same box, so a twin
                # shares the device's NAME and area, not its device id. Accepted risk
                # (2026-11-30 review): a twin under a different device name, or with no
                # device at all, slips past. Pinning the exact list of players per room
                # would catch it, but would go red on every legitimate new speaker.
                key = (area_, (dv.get("name_by_user") or dv.get("name") or "").strip().lower())
                per_dev.setdefault(key, []).append(eid)
            for (area_, name_), eids in sorted(per_dev.items()):
                if len(eids) > 1:
                    twins.append("%s / %s: %s" % (area_, name_, ", ".join(sorted(eids))))
            # A `universal` player stands in for its children; a visible child is the same
            # box twice. Only configuration.yaml knows the children (next to .storage, or in
            # it for mutate's copies). Without the file this part checks nothing, and mutate
            # reports its mutant as skipped rather than caught.
            reg_ = {e["entity_id"]: e for e in _store("core.entity_registry", "entities")}
            for kid in universal_children():
                e = reg_.get(kid)
                if e and not e.get("disabled_by") and not e.get("hidden_by"):
                    twins.append("%s is a child of a universal player but is not hidden" % kid)
            for path, card in found:
                t = ((card.get("filter") or {}).get("template")
                     if card.get("type") == "custom:auto-entities" else None)
                if not isinstance(t, str) or "Now playing" not in t:
                    continue
                for need, why in (("media_title", "does not require a title (phantom 'playing')"),
                                  ("is_hidden_entity", "does not skip hidden twins"),
                                  ("area_id(", "does not require an area (phones, laptops)"),
                                  ("'playing'", "does not test for playing")):
                    if need not in t:
                        twins.append("%s: Now playing %s" % (path, why))
                if "'paused'" in t:
                    twins.append("%s: Now playing lists paused players" % path)
            if twins:
                fail("C50", "%s: a media device shows twice, or Now playing shows noise" % label, twins)

        # C32 - in-app links in markdown land on a view that exists.
        paths = {v.get("path") for v in views}
        dead = []
        for path, card in found:
            text = card.get("content") if card.get("type") == "markdown" else None
            if not isinstance(text, str):
                continue
            targets = set(re.findall(r"/%s/([a-z0-9_-]+)" % re.escape(label), text))
            for m in re.finditer(r"set page = (\{[^}]*\})", text):
                targets |= set(re.findall(r":\s*'([^']+)'", m.group(1)))
            for t in sorted(targets - paths):
                dead.append("%s links to /%s/%s, which is no view" % (path, label, t))
        if dead:
            fail("C32", "%s: a markdown link leads nowhere" % label, dead)

        # C31 - a person badge's colour follows the person.
        pinned = []
        for v in views:
            for i, b in enumerate(v.get("badges") or []):
                if (isinstance(b, dict) and str(b.get("entity", "")).startswith("person.")
                        and b.get("color") not in (None, "state")):
                    pinned.append("%s badge %d %s is always %s" % (v.get("path"), i, b["entity"], b["color"]))
        if pinned:
            fail("C31", "%s: a person badge looks the same at home and away" % label, pinned)

        # C22 - one definition of night.
        # Audit 2026-10-20: the alarm-first definition was copied inline into two Climate cards.
        # A card has no trigger race, so it reads the helper; any template naming both the
        # alarm's night and the schedule is a copy that can drift from the automations'.
        # Review 2026-10-20: matching a spelling ("is_state(...) or") let `states(...) == 'on'`
        # through. No card template names the schedule at all; a tile of the schedule is fine.
        stale = [path for path, card in found
                 if card.get("type") not in ("custom:auto-entities",)
                 and "schedule.climate_night" in own_text(card)
                 and ("{{" in own_text(card) or "{%" in own_text(card))]
        if stale:
            fail("C22", "%s: %d card(s) compute night themselves instead of reading %s"
                 % (label, len(stale), NIGHT_HELPER),
                 stale)

        # C16 - auto-entities matchers are strings.
        listy = []
        for path, card in found:
            if card.get("type") != "custom:auto-entities":
                continue
            for part in ("include", "exclude"):
                for i, r in enumerate(((card.get("filter") or {}).get(part)) or []):
                    for k, val in r.items():
                        if k != "options" and isinstance(val, list):
                            listy.append("%s  %s[%d].%s = %r" % (path, part, i, k, val))
        if listy:
            fail("C16", "%s: %d auto-entities matcher(s) are lists, which match nothing"
                 % (label, len(listy)), listy)

        # C17 - a room card's group is the whole room, not one light category.
        partial = []
        for tname, tdef in sorted(lib.items()):
            js = json.dumps(tdef)
            for m in re.finditer(r"platform\s*===?\s*\\?'magic_areas\\?'", js):
                after = js[m.end():m.end() + 160]
                if "grp" in after[:40] and "_all_lights" not in after:
                    partial.append("%s: ...%s..." % (tname, js[m.start():m.end() + 80]))
        if partial:
            fail("C17", "%s: %d template(s) take ANY Magic Areas light as the room's group"
                 % (label, len(partial)), partial)

        # C51 - the humidity line is a badge on its room page's Environment heading.
        if label == "lovelace":
            ents_ = {e["entity_id"]: e for e in registry_entities()}
            area_name_of = {a["id"]: a["name"] for a in _store("core.area_registry", "areas")}
            room_views = [v for v in views if v.get("subview") and v.get("back_path") == "/lovelace/home"
                          and v.get("path") != "home-classic" and not is_floor_page(v)]
            bad = []
            heads_of = {}
            for v in room_views:
                hs = [c for _, c in cards(v) if c.get("type") == "custom:auto-entities"
                      and (c.get("card") or {}).get("heading") == "Environment"]
                heads_of[v.get("path")] = hs
                envs = [c for c, inc, _ in generators(v)
                        if any((r.get("options") or {}).get("name") == "Temperature" for r in inc)]
                if any((c.get("card") or {}).get("title") == "Environment" for _, c in cards(v)):
                    bad.append("%s: a second 'Environment' title under the heading" % v.get("path"))
                if len(hs) != 1:
                    bad.append("%s: %d Environment heading(s)" % (v.get("path"), len(hs)))
                    continue
                # The heading shows whenever the tiles do: it carries each tile rule as a badge
                # that never displays, so an empty room has no orphan heading.
                carried = [{k: x for k, x in r.items() if k != "options"} for r in hs[0]["filter"]["include"]]
                for c in envs:
                    for r in c["filter"]["include"]:
                        if {k: x for k, x in r.items() if k != "options"} not in carried:
                            bad.append("%s: the heading does not carry the tile rule %r"
                                       % (v.get("path"), {k: x for k, x in r.items() if k != "options"}))
            for lid in sorted(x for x in ents_ if x.startswith("sensor.climate_humidity_line_")):
                e = ents_[lid]
                hum = ents_.get("sensor.climate_humidity_" + lid[len("sensor.climate_humidity_line_"):]) or {}
                if not e.get("area") or e.get("area") != hum.get("area"):
                    bad.append("%s: area %r, but its room's humidity is in %r" % (lid, e.get("area"), hum.get("area")))
                    continue
                shown = [p_ for p_, hs in heads_of.items() for h in hs
                         # rule_matches gives None (unknown) for the state filter: the registry has no
                         # state. Unknown is a match here; the state only hides a fine room's badge.
                         if any(rule_matches(r, e, area_name_of) is not False
                                and not (r.get("options") or {}).get("visibility")
                                for r in h["filter"]["include"])]
                if len(shown) != 1:
                    bad.append("%s: a visible badge on %d room page(s): %s" % (lid, len(shown), shown))
            if bad:
                fail("C51", "%s: a room's humidity line is not a badge on its Environment heading" % label, bad)

        # C52 - CO2 is read from the rooms' resolved sensors, not by device class (2026-12-06). The
        # carbon_dioxide class also covers each meter's raw entity and the CO2 window detector's two
        # statistics maxima, so a class sweep named the bedroom four times on Home's banner.
        swept = []
        for path, card in cards(views, label):
            text = own_text(card)
            if "states.sensor" in text and re.search(r"['\"]carbon_dioxide['\"]", text):
                swept.append("%s finds CO2 by device class" % path)
        if swept:
            fail("C52", "%s: a CO2 reading counts a meter's raw entity or a statistics helper as a room" % label, swept)

        # C53 - every measured room's air changes is on a card (2026-12-06).
        if label == "lovelace":
            # The rooms are the helpers the leak meter writes; a whole-id match, so a longer id
            # (leak_ach_office_2) cannot stand in for a shorter one.
            shown = json.dumps(views)
            hidden = sorted(e["entity_id"] for e in registry_entities()
                            if e["entity_id"].startswith("input_number.leak_ach_")
                            and not re.search(r"(?<![\w.])%s(?!\w)" % re.escape(e["entity_id"]), shown))
            if hidden:
                fail("C53", "%s: a room's measured air changes are shown nowhere" % label, hidden)

        # C6 - no scratch keys
        debris = ["%s/views/%d %r" % (label, i, k)
                  for i, v in enumerate(views) for k in v if k.startswith("_")]
        if debris:
            fail("C6", "%s: %d scratch key(s) left on views" % (label, len(debris)), debris)

    if not fails:
        print("all checks pass")
        return 0
    print("%d FAILURE(S)\n" % len(fails))
    for check, msg, detail in fails:
        print("  [%s] %s" % (check, msg))
        shown = detail if verbose else detail[:4]
        for d in shown:
            print("        %s" % d)
        if not verbose and len(detail) > len(shown):
            print("        ... %d more (-v for all)" % (len(detail) - len(shown)))
        print("")
    return 1


if __name__ == "__main__":
    sys.exit(main())
