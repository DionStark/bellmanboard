# Connecting a PMS (no code per system)

Settings → PMS connection (GM) or Our hotels → hotel → PMS connection
(Owner).

1. **PMS** — pick a preset: HotelKey (pilot), Opera or Generic. The
   preset only pre-fills the profile; everything stays editable.
2. **Source**
   - *File upload* — staff upload the PMS export on the Day page.
   - *HTTPS address* — BellmanBoard fetches the export on schedule
     (optional `Authorization` header value, kept hidden after saving).
   - *Drop folder* — the PMS writes files into a folder on the server
     (inside `BB_PMS_DROP_DIR`); the newest file is read.
3. **Format** — CSV (any delimiter) or JSON (`records_path` points to the
   list, e.g. `data.rooms`).
4. **Profile** — which column holds the room number, which holds the
   room's state, and the state → day-type table, e.g.
   `Departure=checkout`, `Stayover=stayover`, `Arrival=arrival`,
   `Vacant=vacant_clean`. Optional occupied / DND columns and values,
   and values to skip (out of order).
5. **Preview** — upload a real export: the screen lists the columns found
   and how each room would be read, with any unknown states. Fix the
   profile until the preview is clean, then switch on **Pull on
   schedule** (default every 60 minutes).

Rules: rooms not in the room stock are reported, never created; a pull
never overwrites a room whose cleaning has started; every pull is logged
(Settings → PMS log, Operator → System → PMS).

The HotelKey preset uses the column names of HotelKey's room-status
export (Room, Reservation Status, Front Desk Status, DND). Confirm them
with the pilot hotel's real file in Preview before switching the
schedule on.
