# Roles and permissions (generated from bellmanboard/roles.py)

Owner decisions of 07.12.2026 and 09.12.2026 (docs/DECISIONS.md). ✓ = the role holds the capability. The server checks the capability on every route and again in the service layer.

Housekeepers (HK) sign in with a login and password to the phone app only (`hk.work`), never to the manager panel. During a GM vacation the nearest enabled step (AGM → OM → RDM → FOM) additionally holds every GM capability except `staff.manage`.

| Capability | GM | AGM | OM | RDM | FOM | EHK | HKS | FOS | GSM | GSS | NA | SK | Chk | Mnt | HK | Own | Op |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `rooms.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ |  |  |  |
| `rooms.clean` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |
| `rooms.status` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |  |  |  |
| `rooms.assign` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |
| `day.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |
| `timers.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  | ✓ |  |  |  |
| `floorplan.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |
| `tv.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |
| `alerts.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  | ✓ |  |  |  |  |  |  |
| `stats.view` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `stats.person` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `payroll.view` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `timesheets.edit` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `staffing.approve` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `training.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `history.view` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `tickets.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |
| `tickets.create` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |
| `tickets.work` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  | ✓ |  |  |  |
| `tickets.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `guest_requests.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `guest_requests.create` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `guest_requests.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `supplies.view` | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ |  |  |  |  | ✓ |  | ✓ |  |  |  |
| `supplies.manage` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  | ✓ |  |  |  |  |  |
| `supplies.stock` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  | ✓ |  |  |  |  |  |
| `laundry.view` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  | ✓ |  |  |  |  |  |
| `laundry.manage` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `hk.work` |  |  |  |  |  |  |  |  |  |  |  |  |  |  | ✓ |  |  |
| `daylog.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `handover.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  | ✓ |  |  |  |
| `handover.comment` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |  |  |  |
| `inspections.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | ✓ |  |  |  |  |
| `inspections.perform` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | ✓ |  |  |  |  |
| `photos.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  | ✓ |  |  |  |  |
| `photos.upload` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | ✓ |  |  |  |  |
| `reports.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |  |  |  |  |  |
| `reports.archive` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| `reports.manage_templates` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `staff.view` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `staff.manage` | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `settings.view` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `settings.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `standards.manage` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `roomstock.manage` |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `pms.manage` |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `announcements.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| `announcements.create` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |  |  |  |  |  |
| `lostfound.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `lostfound.manage` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `dnd.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |
| `pm.view` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  | ✓ |  |  |  |
| `pm.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  | ✓ |  |  |  |
| `incidents.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  |  |
| `incidents.manage` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |
| `rounds.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  | ✓ |  |  |  |
| `rounds.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `rounds.perform` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  | ✓ |  |  |  |
| `minibar.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  | ✓ |  |  |  |  |
| `minibar.manage` | ✓ | ✓ | ✓ | ✓ |  | ✓ |  |  |  |  |  |  |  |  |  |  |  |
| `vacation.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
| `integrations.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |  |  |  |  |  | ✓ |  |
| `nightaudit.view` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  | ✓ |  |  |  |  |  |  |
| `nightaudit.perform` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |  | ✓ |  |  |  |  |  |  |
| `remarks.send` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |  |  |  |  |
| `hotels.manage` |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  | ✓ |  |
| `platform.tech` |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  | ✓ | ✓ |
| `platform.view_hotels` |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  | ✓ |

Abbreviations are for this table only; screens always show full job titles: GM = General Manager, AGM = Assistant General Manager, OM = Operations Manager, RDM = Rooms Division Manager, FOM = Front Office Manager, EHK = Executive Housekeeper, HKS = Housekeeping Supervisor, FOS = Front Office Supervisor, GSM = Guest Service Manager, GSS = Guest Service Supervisor, NA = Night Auditor, SK = Storekeeper / Purchasing, Chk = Room Checker, Mnt = Maintenance, HK = Housekeeper, Own = Owner, Op = Operator.
