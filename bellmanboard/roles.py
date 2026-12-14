"""Role catalogue and permission matrix for BellmanBoard.

One code base for every hotel; the platform Owner enables the roles a
hotel needs (toggles are for ROLES only -- every product module is
always on).  Role keys are internal identifiers; screens always show
the full job title.

Owner decisions of 2026-12-07 (docs/DECISIONS.md) are baked in here:

- Only the General Manager manages staff (accounts, roles, blocking).
- Assistant GM and Operations Manager hold everything the GM holds
  EXCEPT staff management.
- Every manager role and Maintenance see live timers; Housekeeping
  Supervisor and Room Checker never see time.
- The per-employee statistics page: GM, AGM, OM only.
- Front Office Manager has no GM sections (staff, settings, stats);
  reports = only templates the GM assigned to the role.
- Rooms Division Manager: FOM + EHK contours, statistics, timers; no
  hotel settings, no staff.
- Housekeepers sign in with a login and password like everyone else, but
  they get no manager panel: only the mobile Housekeeping screens
  (start/end shift, breaks, rooms with photos, laundry, public areas,
  their weekly hours).  They never see cleaning times.
- Operator = system administrator / support (the former Sysadmin role
  is merged into it).  The Operator always sees hotel data, read-only,
  and every look is written to the audit log.
- Night Auditor (09.12): reports to the FOM; night-audit checklist and
  night work (guest requests, tickets, incidents, lost & found, rounds);
  no staff, statistics, settings or timers.
- GM vacation: the nearest enabled step below the GM receives the GM's
  rights except staff management for the vacation window.
"""

# key -> (full title, scope)  scope: platform | hotel
ROLES = {
    "OWNER": ("Owner", "platform"),
    "OPERATOR": ("Operator", "platform"),
    "GM": ("General Manager", "hotel"),
    "AGM": ("Assistant General Manager", "hotel"),
    "OM": ("Operations Manager", "hotel"),
    "RDM": ("Rooms Division Manager", "hotel"),
    "FOM": ("Front Office Manager", "hotel"),
    "EHK": ("Executive Housekeeper", "hotel"),
    "HKS": ("Housekeeping Supervisor", "hotel"),
    "FOS": ("Front Office Supervisor", "hotel"),
    "GSM": ("Guest Service Manager", "hotel"),
    "GSS": ("Guest Service Supervisor", "hotel"),
    "NIGHT_AUDITOR": ("Night Auditor", "hotel"),
    "STOREKEEPER": ("Storekeeper / Purchasing", "hotel"),
    "CHECKER": ("Room Checker", "hotel"),
    "MAINTENANCE": ("Maintenance", "hotel"),
    "HOUSEKEEPER": ("Housekeeper", "hotel"),
}

# Roles that cannot sign in at all (none at present).
NO_WEB_LOGIN = set()
# Roles that sign in to the mobile Housekeeping screens only, never to
# the manager panel (not offered as report recipients, assignees of
# guest requests and the like).
NO_PANEL = {"HOUSEKEEPER"}

CAPS = [
    "rooms.view", "rooms.clean", "rooms.status", "rooms.assign",
    "day.manage", "timers.view",
    "floorplan.view", "tv.view", "alerts.view",
    "stats.view", "stats.person", "payroll.view", "timesheets.edit",
    "staffing.approve", "training.manage",
    "history.view",
    "tickets.view", "tickets.create", "tickets.work", "tickets.manage",
    "guest_requests.view", "guest_requests.create",
    "guest_requests.manage",
    "supplies.view", "supplies.manage", "supplies.stock",
    "laundry.view", "laundry.manage", "hk.work",
    "daylog.view", "handover.view", "handover.comment",
    "inspections.view", "inspections.perform",
    "photos.view", "photos.upload",
    "reports.view", "reports.archive", "reports.manage_templates",
    "staff.view", "staff.manage",
    "settings.view", "settings.manage", "standards.manage",
    "roomstock.manage", "pms.manage",
    "announcements.view", "announcements.create",
    "lostfound.view", "lostfound.manage",
    "dnd.manage",
    "pm.view", "pm.manage",
    "incidents.view", "incidents.manage",
    "rounds.view", "rounds.manage", "rounds.perform",
    "minibar.view", "minibar.manage",
    "vacation.manage", "integrations.manage",
    # next block 09.12: night audit, photo remarks
    "nightaudit.view", "nightaudit.perform", "remarks.send",
    # platform
    "hotels.manage", "platform.tech", "platform.view_hotels",
]

PLATFORM_CAPS = {"hotels.manage", "platform.tech", "platform.view_hotels"}

# The phone app is HK only.  Room stock and the PMS connection are set
# up by the platform Owner alone (owner decision, 09.12 evening): the
# GM contour reaches them through the hotel card under `hotels.manage`,
# never through its own caps.
_GM = set(CAPS) - PLATFORM_CAPS - {"hk.work", "roomstock.manage",
                                   "pms.manage"}
_STAFF_MGMT = {"staff.manage"}

_FOM = {
    "training.manage",
    "inspections.view", "inspections.perform",   # checks without a Room Checker
    "timesheets.edit",
    "rooms.view", "rooms.clean", "rooms.status", "rooms.assign",
    "day.manage", "timers.view", "floorplan.view", "tv.view",
    "alerts.view", "photos.view", "photos.upload",
    "tickets.view", "tickets.create", "tickets.manage",
    "guest_requests.view", "guest_requests.create",
    "guest_requests.manage",
    "lostfound.view", "lostfound.manage", "dnd.manage",
    "daylog.view", "handover.view", "handover.comment",
    "announcements.view", "announcements.create",
    "inspections.view", "reports.view", "reports.archive",
    "incidents.view", "incidents.manage", "rounds.view",
    "rounds.perform", "minibar.view",
    "nightaudit.view", "nightaudit.perform", "remarks.send",
}

_EHK = {
    "training.manage",
    "timesheets.edit",
    "rooms.view", "rooms.clean", "rooms.status", "rooms.assign",
    "day.manage", "timers.view", "floorplan.view", "tv.view",
    "alerts.view", "photos.view", "photos.upload",
    "tickets.view", "tickets.create", "tickets.manage",
    "supplies.view", "supplies.manage", "supplies.stock",
    "laundry.view", "laundry.manage", "dnd.manage",
    "announcements.view", "announcements.create",
    "daylog.view", "handover.view", "handover.comment",
    "standards.manage", "inspections.view", "inspections.perform",
    "lostfound.view", "reports.view", "reports.archive",
    "minibar.view", "minibar.manage", "rounds.view", "rounds.perform",
    "incidents.view", "incidents.manage",
    # Guest requests are open to every manager role (owner, 19.11).
    "guest_requests.view", "guest_requests.create",
    "guest_requests.manage",
    "remarks.send",
}

ROLE_CAPS = {
    "OWNER": {"hotels.manage", "platform.tech", "integrations.manage",
              "platform.mail"},
    "OPERATOR": {"platform.tech", "platform.view_hotels", "platform.mail"},
    "GM": set(_GM),
    "AGM": set(_GM) - _STAFF_MGMT,
    "OM": set(_GM) - _STAFF_MGMT,
    "RDM": (_FOM | _EHK | {"stats.view", "history.view", "pm.view",
                           "staff.view"}) - {"settings.view"},
    "FOM": set(_FOM),
    "EHK": set(_EHK),
    # Housekeeping Supervisor: never sees timers or time.
    "HKS": {
        "rooms.view", "rooms.clean", "rooms.status", "rooms.assign",
        "day.manage", "floorplan.view", "photos.view", "photos.upload",
        "tickets.view", "tickets.create", "dnd.manage",
        "handover.view", "handover.comment", "announcements.view",
        "supplies.view", "inspections.view", "inspections.perform",
        "lostfound.view", "minibar.view", "rounds.view",
        "rounds.perform", "remarks.send", "reports.archive",
    },
    "FOS": {
        "rooms.view", "rooms.status", "timers.view", "floorplan.view",
        "tv.view", "alerts.view", "lostfound.view", "lostfound.manage",
        "dnd.manage", "tickets.view", "tickets.create", "daylog.view",
        "handover.view", "handover.comment", "announcements.view",
        "guest_requests.view", "guest_requests.create",
        "guest_requests.manage",          # owner, 09.12: FOS closes them
        "incidents.view", "incidents.manage", "rounds.view",
        "rounds.perform", "nightaudit.view", "nightaudit.perform",
        "remarks.send", "reports.archive",
    },
    "GSM": {
        "rooms.view", "timers.view", "floorplan.view", "tv.view",
        "guest_requests.view", "guest_requests.create",
        "guest_requests.manage", "lostfound.view", "lostfound.manage",
        "dnd.manage", "daylog.view", "tickets.view", "tickets.create",
        "photos.view", "announcements.view", "announcements.create",
        "reports.view", "reports.archive", "incidents.view", "incidents.manage",
        "remarks.send",
    },
    "GSS": {
        "rooms.view", "timers.view", "floorplan.view", "tv.view",
        "guest_requests.view", "guest_requests.create",
        "guest_requests.manage", "lostfound.view", "lostfound.manage",
        "dnd.manage", "daylog.view", "tickets.view", "tickets.create",
        "announcements.view", "incidents.view", "incidents.manage",
        "remarks.send", "reports.archive",
    },
    # Night Auditor (owner, 09.12): reports to the FOM.  The night-audit
    # checklist and the night's work -- guest requests, repair tickets,
    # incidents, lost & found, rounds.  No staff, no statistics, no
    # settings, no timers.
    "NIGHT_AUDITOR": {
        "rooms.view", "rooms.status", "floorplan.view", "dnd.manage",
        "guest_requests.view", "guest_requests.create",
        "guest_requests.manage",
        "tickets.view", "tickets.create",
        "incidents.view", "incidents.manage",
        "lostfound.view", "lostfound.manage",
        "rounds.view", "rounds.perform",
        "daylog.view", "handover.view", "handover.comment",
        "announcements.view", "alerts.view",
        "nightaudit.view", "nightaudit.perform", "reports.archive",
    },
    # Storekeeper / Purchasing (owner, 09.12): everything about stock --
    # items, par levels, orders, counts, floor requests; no rooms, staff,
    # settings or statistics.  Reports to the Executive Housekeeper.
    "STOREKEEPER": {
        "supplies.view", "supplies.manage", "supplies.stock",
        "laundry.view", "announcements.view", "reports.archive",
    },
    "CHECKER": {
        "rooms.view", "photos.view", "photos.upload", "tickets.create",
        "dnd.manage", "inspections.view", "inspections.perform",
        "announcements.view", "minibar.view", "reports.archive",
    },
    "MAINTENANCE": {
        "rooms.view", "floorplan.view", "tickets.view", "tickets.work",
        "handover.view", "supplies.view", "timers.view",
        "announcements.view", "pm.view", "pm.manage",
        "rounds.view", "rounds.perform", "incidents.view",
        "reports.archive",
    },
    "HOUSEKEEPER": {"hk.work"},
}

# Vacation delegation: order of the steps below the GM (owner, 07.12).
VACATION_ORDER = ("AGM", "OM", "RDM", "FOM")
VACATION_CAPS = set(_GM) - _STAFF_MGMT

# Reporting pyramid: role -> direct superior role.  A step is skipped
# when the hotel has not enabled that role; the GM is the top.
SUPERIOR = {
    "HOUSEKEEPER": "HKS",
    "HKS": "EHK",
    "CHECKER": "EHK",
    "MAINTENANCE": "EHK",
    "EHK": "RDM",
    "FOS": "FOM",
    "NIGHT_AUDITOR": "FOM",
    "STOREKEEPER": "EHK",
    "GSS": "GSM",
    "GSM": "FOM",
    "FOM": "RDM",
    "RDM": "AGM",
    "AGM": "OM",
    "OM": "GM",
    "GM": None,
}


def title(role):
    return ROLES[role][0]


def scope(role):
    return ROLES[role][1]


def caps_for(role):
    return ROLE_CAPS.get(role, set())


def _caps_of(subject):
    """`subject` is either a role key or an account mapping.  An
    account resolved by the web layer carries `_caps` (role caps plus
    any active vacation grant)."""
    if isinstance(subject, str):
        return caps_for(subject)
    try:
        caps = subject["_caps"]
    except (KeyError, IndexError, TypeError):
        caps = None
    if caps is not None:
        return caps
    return caps_for(subject["role"])


def has_cap(subject, cap):
    return cap in _caps_of(subject)


def sees_timers(subject):
    return has_cap(subject, "timers.view")


def hotel_roles():
    return [k for k, (_, sc) in ROLES.items() if sc == "hotel"]


def assignable_roles(by_role):
    """Roles an account may hand out.  Only staff managers (the GM)
    assign roles, and never a platform role."""
    if "staff.manage" not in caps_for(by_role):
        return []
    return hotel_roles()


def superior_chain(role, enabled_roles, overrides=None):
    """Superiors of `role`, nearest first, skipping roles the hotel
    has not enabled.  `overrides` is the hotel's own reporting map
    (services.hotel_superiors): role -> superior role, '' for "nobody
    above"; roles it does not name keep the built-in SUPERIOR line."""
    above = dict(SUPERIOR)
    if overrides:
        for r, sup in overrides.items():
            above[r] = sup or None
    chain = []
    cur = above.get(role)
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        if cur in enabled_roles:
            chain.append(cur)
        cur = above.get(cur)
    return chain


def vacation_deputy_role(enabled_roles):
    for role in VACATION_ORDER:
        if role in enabled_roles:
            return role
    return None
