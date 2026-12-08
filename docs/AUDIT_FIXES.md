# Audit of 07.12.2026: finding → fix → proof

| ID | Finding in clean v2 | Fix | Proof (test) |
|---|---|---|---|
| C-1 | Any employee could create a GM via `/staff/create` | Capability on every route (`HOTEL:staff.manage`); only the GM holds it | `test_c1_housekeeping_cannot_create_gm` |
| C-2 | Any employee could create a GM in another hotel via `/admin/hotels/gm` | Route requires `hotels.manage` (Owner) | `test_c2_no_cross_hotel_gm_creation` |
| H-1 | Start/Finish without rights; no status order; Check of an uncleaned room | `rooms.clean` / `inspections.perform`; state machine with atomic transitions; return on failed inspection; every session kept | `test_h1_*`, `test_cleaning_state_machine`, `test_rights_on_cleaning` |
| H-2 | No sign-in lockout | 5 failures per e-mail / 30 per address → 15 min | `test_lockout_after_failures` |
| H-3 | Password change without current password; "1" accepted | Current password required; policy 10+ chars | `test_h3_*` |
| H-4 | No security headers; cookie not Secure | CSP, XFO, nosniff, HSTS, Secure cookies | `test_h4_*` |
| M-1 | Any user could trigger backups | `platform.tech` only | `test_m1_*` |
| M-2 | Unhandled exceptions dropped connections | Neutral 500 page with request ID; error recorded and explained | `test_errors_are_neutral_and_recorded` |
| M-3 | Unbounded request body; uploads unchecked | Size limits; image sniffing; random names; hotel-bound file serving | `test_body_limit`, `test_upload_rejects_non_images`, `test_photo_and_report_files_are_hotel_bound` |
| M-4 | Default secret fallback | Refuses to start without a 32+ char secret | `test_serve_refuses_weak_secret` |
| L-1 | PBKDF2 240 000 | 600 000 + rehash on sign-in | — |
| L-2 | Session tokens stored in clear; logout without CSRF | SHA-256 stored; CSRF on logout | `test_session_token_is_not_stored_in_clear`, `test_csrf_and_origin` |
| L-3 | Audit only of sign-ins; hard deletes | Audit of sensitive actions; soft delete | `test_soft_delete_keeps_record` |
| F-1 | Housekeeping Supervisor got 403 on the board | Assignment picker no longer needs the staff list | page sweep test |
| F-2 | Hotel day in UTC | Hotel time zone everywhere | `test_hotel_local_day_not_utc` |
| F-3 | No day loading / room types | Manual list, PMS file, PMS schedule, types per room | `test_manual_day_*`, `test_hotelkey_profile_maps_export` |
| F-4 | New standards had no effect | Latest active, building-specific first | `test_new_standard_changes_the_numbers` |
| F-5 | Spot checks only on page view; MISSED never set | Scheduler every minute; day close → MISSED in Inspections and Handover | `test_spot_checks_fire_pick_ready_room_and_go_missed` |
| F-6 | Board written on GET | Board only from explicit day loading | — |
| F-7 | No busy timeout | WAL + 15 s busy timeout | — |
| F-8 | Tickets counted by creation date | Closed counted by close date (hotel time) | `test_stats_count_sessions_and_tickets_by_close_date` |
| F-9 | Design drift (unstyled filters, pale tiles) | Etalon markup: segmented filters, status tiles, room tiles | screenshots |
| F-10 | Maintenance timers contradiction | Owner decision 07.12: Maintenance sees timers | `test_role_matrix_owner_decisions` |

Restored functions lost in v2: photos before/after with viewing, report
files and pyramid delivery with inbox, supplies stock and restock, item
editing, ticket triage with OOO, guest-request assignment, Lost & found
statuses and search, DND / Occupied / Urgent, TV board, floor plan,
alerts, timesheet and payroll, 2FA, password reset, temporary passwords,
full French, personal statistics page (GM/AGM/OM), GM vacation
delegation (owner rule 07.12), laundry and public areas input.

New by owner decision 07.12: planned maintenance, incidents, rounds,
minibar (always on); Operator console; PMS connector by profile
(HotelKey preset); API, webhooks and SSO per hotel (off by default).
