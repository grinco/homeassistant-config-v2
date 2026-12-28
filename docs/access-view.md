# Admin → Access: who is signed in, from where

Since 2026-10-28 this page runs on **Access Guard** (`grinco/ha-access-guard`, installed through
HACS — never copied in by hand). Its design, security model and tests live in that repository;
this note records only how the house uses it.

Since 0.4.0 (2026-12-28) there are **no sensors**: every Home Assistant account can read a sensor,
so names and addresses were readable by the whole house. The page is one card of our own,
`house-access` in `lovelace-dashboards/house-cards.js`, which asks `access_guard.get_details` as the
person looking. Access Guard refuses anyone but an administrator; hiding the page is not what
protects it. The card holds the answer only while the page is open and stores nothing;
the two pushes below still carry names and addresses to the phones they go to.

| Part | Source |
|---|---|
| *No second factor* | administrators who sign in with a password alone; shown only when there is one |
| *Logins* | every login, last used first; *Sign out* asks once more, then `access_guard.sign_out`. Sessions, never accounts: the person signs in again |
| *Alerts* | the last 25, in full. Home Assistant's own notification only says that there is one |
| *Banned addresses* | Home Assistant's IP bans; *Unban* asks once more, then `access_guard.unban` |
| *Recent activity* | the last 25 actions a person ran |
| new-login push | `automation.house_new_home_assistant_login`, on the `access_guard_new_login` event, to both adults |
| alert push | the integration's own notify option, to one adult's phone only, so an alert about one login carries *Sign out this login* (a tap is accepted only for a button the integration sent itself, so a fan-out automation could not carry it). The 0.2.0 fan-out automation to both adults was deleted on 2026-10-28 |

The page reads again every 30 seconds while it is in front, and after each action. The recorder
leaves out `access_guard_new_login`, `access_guard_login_removed`, `access_guard_anomaly` and
`access_guard_unbanned`, which carry the same addresses.
Tests: `tests/dashboards/housecards.py`.

Options: the country file is `/config/tools/geo/dbip-country-lite.csv.gz` (DB-IP Lite, offline;
attribution on the page) and the home public address comes from `sensor.home_door_wan_ip`.

It replaced a stopgap from the same morning — a `command_line` sensor parsing `.storage/auth` and
a template activity sensor — removed from `configuration.yaml` (backup
`configuration.yaml.bak.20261028-accessguard`).
