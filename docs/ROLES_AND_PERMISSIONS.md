# Roles and permissions — BellmanBoard clean v2

Generated from `bellmanboard/roles.py` (the single source of truth).
Job titles are always shown in full on screen.

| Role | Sees timers | Capabilities |
|---|---|---|
| Owner (platform) | no | hotels.manage, platform.tech, roomstock.manage, settings.manage, settings.view |
| System Administrator (platform) | no | platform.tech |
| Operator (platform) | no | hotels.manage |
| General Manager (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.manage, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.manage_templates, reports.view, rooms.manage, rooms.view, roomstock.manage, settings.manage, settings.view, staff.manage, staff.view, standards.manage, stats.view, supplies.manage, supplies.view, tickets.create, tickets.manage, tickets.view, tickets.work, timers.view |
| Operations Manager (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.manage, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.manage_templates, reports.view, rooms.manage, rooms.view, roomstock.manage, settings.manage, settings.view, staff.manage, staff.view, standards.manage, stats.view, supplies.manage, supplies.view, tickets.create, tickets.manage, tickets.view, tickets.work, timers.view |
| Assistant General Manager (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.manage, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.manage_templates, reports.view, rooms.manage, rooms.view, roomstock.manage, settings.manage, settings.view, staff.manage, staff.view, standards.manage, stats.view, supplies.manage, supplies.view, tickets.create, tickets.manage, tickets.view, tickets.work, timers.view |
| Rooms Division Manager (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.manage, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.view, rooms.manage, rooms.view, settings.view, staff.view, standards.manage, stats.view, supplies.manage, supplies.view, tickets.create, tickets.manage, tickets.view, timers.view |
| Front Office Manager (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.view, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.view, rooms.manage, rooms.view, settings.view, staff.view, supplies.view, tickets.create, tickets.manage, tickets.view, timers.view |
| Executive Housekeeper (hotel) | yes | announcements.create, announcements.view, day.manage, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.manage, laundry.view, lostfound.manage, lostfound.view, photos.view, reports.view, rooms.manage, rooms.view, settings.view, staff.view, standards.manage, supplies.manage, supplies.view, tickets.create, tickets.manage, tickets.view, timers.view |
| Housekeeping Supervisor (hotel) | no | announcements.view, day.manage, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, inspections.perform, inspections.view, laundry.view, lostfound.view, photos.view, rooms.view, supplies.view, tickets.create, tickets.view |
| Front Office Supervisor (hotel) | yes | announcements.view, daylog.view, guest_requests.create, guest_requests.manage, guest_requests.view, handover.comment, handover.view, lostfound.manage, lostfound.view, rooms.view, tickets.create, tickets.view, timers.view |
| Guest Service Manager (hotel) | yes | announcements.create, announcements.view, guest_requests.create, guest_requests.manage, guest_requests.view, inspections.view, lostfound.manage, lostfound.view, photos.view, reports.view, rooms.view, tickets.create, tickets.view, timers.view |
| Guest Service Supervisor (hotel) | yes | announcements.view, guest_requests.create, guest_requests.manage, guest_requests.view, lostfound.manage, lostfound.view, photos.view, reports.view, rooms.view, tickets.create, tickets.view, timers.view |
| Room Checker (hotel) | no | announcements.view, inspections.perform, inspections.view, photos.view, rooms.view, tickets.create |
| Maintenance (hotel) | no | announcements.view, daylog.view, handover.view, rooms.view, supplies.view, tickets.view, tickets.work |
| Housekeeper (hotel) | no | announcements.view, rooms.view, tickets.create |

## Reporting pyramid (superior chain)

| Role | Reports to |
|---|---|
| Housekeeper | Housekeeping Supervisor |
| Housekeeping Supervisor | Executive Housekeeper |
| Room Checker | Executive Housekeeper |
| Maintenance | Executive Housekeeper |
| Executive Housekeeper | Rooms Division Manager |
| Front Office Supervisor | Front Office Manager |
| Guest Service Supervisor | Guest Service Manager |
| Guest Service Manager | Front Office Manager |
| Front Office Manager | Rooms Division Manager |
| Rooms Division Manager | Assistant General Manager |
| Assistant General Manager | General Manager |
| Operations Manager | General Manager |
| General Manager | — |

Notes: Operations Manager and Assistant General Manager hold
the full General Manager capability set (owner decision
2026-11-19). Per-employee statistics exist only in the
Statistics section (stats.view: GM/OM/AGM/RDM). The
Housekeeping Supervisor and Housekeeper never see timers
or times. Guest requests are available to every manager
role. Maintenance sees and works only tasks assigned to
them personally (record-level check in services.py).
