# Data model — BellmanBoard clean v2

SQLite. A fresh install is empty: no hotels, no accounts, no
demo data. Migrations are versioned via `schema_meta`.

- **schema_meta**: key, value
- **hotels**: id, name, created_at, manual_day_upload, spot_checks_per_day, spot_window_start, spot_window_end
- **hotel_roles**: hotel_id, role
- **accounts**: id, hotel_id, email, full_name, role, password_hash, color, lang, active, created_at, created_by
- **sessions**: token, account_id, security_version, created_at, expires_at
- **account_security**: account_id, session_version
- **rooms**: id, hotel_id, number, building, floor, out_of_order
- **day_rooms**: id, hotel_id, room_id, date, kind, status, assignee_id, started_at, finished_at, checked_by, checked_at
- **clean_photos**: id, hotel_id, day_room_id, phase, stored_name, uploaded_by, uploaded_at
- **tickets**: id, hotel_id, room_id, title, details, urgency, status, created_by, assignee_id, created_at, closed_at, closed_by
- **guest_requests**: id, hotel_id, room_id, text, status, created_by, assignee_id, created_at, done_at, done_by
- **supply_categories**: id, hotel_id, name, active
- **supply_subcategories**: id, hotel_id, category_id, name, active
- **supply_items**: id, hotel_id, category_id, subcategory_id, name, unit, par_level, active
- **laundry_records**: id, hotel_id, date, performer_id, loads, minutes
- **public_area_records**: id, hotel_id, date, zone, performer_id, minutes
- **day_log**: id, hotel_id, date, actor_id, action, room_number, started_at, finished_at, details
- **handover_comments**: id, hotel_id, date, author_id, text, created_at
- **spot_check_tasks**: id, hotel_id, date, trigger_at, room_id, assignee_id, status, photo_id, completed_at, reminded_at
- **report_templates**: id, hotel_id, name, source_name, fields, active, created_by, created_at
- **report_template_roles**: template_id, role
- **report_runs**: id, hotel_id, template_id, generated_by, period_from, period_to, body, created_at
- **announcements**: id, hotel_id, author_id, text, created_at
- **lost_found**: id, hotel_id, room_id, description, status, created_by, created_at
- **hotel_standards**: id, hotel_id, name, minutes, kind
- **access_log**: id, account_id, action, detail, created_at
