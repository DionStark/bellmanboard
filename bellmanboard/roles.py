"""Role catalogue and permission matrix for BellmanBoard (clean build).

One code base for every hotel; a hotel enables the roles it needs.
Role keys are internal identifiers only -- screens always show the full
job title, never an abbreviation (owner rule, 2026-11-06).

Permission model
----------------
Each role maps to a set of capability strings.  Pages and actions check
capabilities on the server for every request, and record-level checks
(ownership / assignment) are done in the service layer.

Owner decisions baked in here (latest wins, see MEMORY.md):
- Timers: every manager role sees live timers; Housekeeping Supervisor
  and Housekeeper never see time (owner decision 2026-11-19, evening).
- Operations Manager and Assistant General Manager are FULL duplicates
  of the General Manager (owner decision 2026-11-19, evening).
- Per-employee statistics live only in the Statistics section and only
  for GM / OM / AGM / Rooms Division Manager.
- Guest requests are available to every manager role (2026-11-19).
- Repair tickets are visible to Front Office Manager and Housekeeping
  Supervisor; Maintenance works them.
"""

# key -> (full title, scope)  scope: platform | hotel
ROLES = {
    "OWNER": ("Owner", "platform"),
    "SYSADMIN": ("System Administrator", "platform"),
    "OPERATOR": ("Operator", "platform"),
    "GM": ("General Manager", "hotel"),
    "OM": ("Operations Manager", "hotel"),
    "AGM": ("Assistant General Manager", "hotel"),
    "RDM": ("Rooms Division Manager", "hotel"),
    "FOM": ("Front Office Manager", "hotel"),
    "EHK": ("Executive Housekeeper", "hotel"),
    "HKS": ("Housekeeping Supervisor", "hotel"),
    "FOS": ("Front Office Supervisor", "hotel"),
    "GSM": ("Guest Service Manager", "hotel"),
    "GSS": ("Guest Service Supervisor", "hotel"),
    "CHECKER": ("Room Checker", "hotel"),
    "MAINTENANCE": ("Maintenance", "hotel"),
    "HOUSEKEEPER": ("Housekeeper", "hotel"),
}

# Capabilities
CAPS = [
    "rooms.view", "rooms.manage",
    "day.manage",
    "timers.view",
    "stats.view",
    "tickets.view", "tickets.create", "tickets.work", "tickets.manage",
    "guest_requests.view", "guest_requests.create", "guest_requests.manage",
    "supplies.view", "supplies.manage",
    "laundry.view", "laundry.manage",
    "daylog.view",
    "handover.view", "handover.comment",
    "inspections.view", "inspections.perform",
    "reports.view", "reports.manage_templates",
    "staff.view", "staff.manage",
    "settings.view", "settings.manage",
    "standards.manage",
    "announcements.view", "announcements.create",
    "lostfound.view", "lostfound.manage",
    "photos.view",
    "hotels.manage",          # platform: create hotels, enable roles
    "platform.tech",          # platform: tech state, backups
    "roomstock.manage",
]

_GM = set(CAPS) - {"hotels.manage", "platform.tech"}

# Roles that duplicate the General Manager in full (owner decision).
GM_DUPLICATES = ("GM", "OM", "AGM")

_MANAGER_BASE = {
    "rooms.view", "rooms.manage", "day.manage",
    "tickets.view", "tickets.create",
    "guest_requests.view", "guest_requests.create", "guest_requests.manage",
    "supplies.view",
    "laundry.view",
    "daylog.view",
    "handover.view", "handover.comment",
    "inspections.view",
    "reports.view", "photos.view",
    "announcements.view", "announcements.create",
    "lostfound.view", "lostfound.manage",
}

ROLE_CAPS = {
    "OWNER": {"hotels.manage", "platform.tech", "roomstock.manage",
              "settings.view", "settings.manage"},
    "SYSADMIN": {"platform.tech"},
    "OPERATOR": {"hotels.manage"},
    "GM": set(_GM),
    "OM": set(_GM),
    "AGM": set(_GM),
    # Rooms Division Manager: FOM + EHK contours + statistics + timers.
    "RDM": set(_MANAGER_BASE) | {
        "timers.view", "stats.view",
        "supplies.manage", "laundry.manage", "standards.manage",
        "tickets.manage", "staff.view", "inspections.perform",
        "settings.view",
    },
    "FOM": set(_MANAGER_BASE) | {
        "timers.view", "tickets.manage", "staff.view", "settings.view",
    },
    "EHK": set(_MANAGER_BASE) | {
        "timers.view", "supplies.manage", "laundry.manage",
        "standards.manage", "tickets.manage", "staff.view",
        "inspections.perform", "settings.view",
    },
    # Housekeeping Supervisor: NEVER timers / time (owner rule).
    "HKS": {
        "rooms.view", "day.manage",
        "tickets.view", "tickets.create",
        "guest_requests.view", "guest_requests.create", "guest_requests.manage",
        "supplies.view", "laundry.view",
        "handover.view", "handover.comment",
        "inspections.view", "inspections.perform",
        "announcements.view", "lostfound.view", "photos.view",
    },
    "FOS": {
        "rooms.view",
        "tickets.view", "tickets.create",
        "guest_requests.view", "guest_requests.create", "guest_requests.manage",
        "timers.view",
        "daylog.view", "handover.view", "handover.comment",
        "announcements.view", "lostfound.view", "lostfound.manage",
    },
    # GSM/GSS in the live draft have NO handover and NO day log
    # (verified live 2026-12-06 during inventory) -- aligned to the
    # live product, flagged in the transfer table.
    "GSM": {
        "rooms.view",
        "tickets.view", "tickets.create",
        "guest_requests.view", "guest_requests.create", "guest_requests.manage",
        "timers.view",
        "inspections.view", "photos.view",
        "announcements.view", "announcements.create",
        "lostfound.view", "lostfound.manage", "reports.view",
    },
    "GSS": {
        "rooms.view",
        "tickets.view", "tickets.create",
        "guest_requests.view", "guest_requests.create", "guest_requests.manage",
        "timers.view", "photos.view", "reports.view",
        "announcements.view", "lostfound.view", "lostfound.manage",
    },
    "CHECKER": {
        "rooms.view", "tickets.create", "inspections.view",
        "inspections.perform", "announcements.view", "photos.view",
    },
    "MAINTENANCE": {
        "rooms.view", "tickets.view", "tickets.work",
        "handover.view", "daylog.view", "supplies.view",
        "announcements.view",
    },
    "HOUSEKEEPER": {
        "rooms.view", "tickets.create", "announcements.view",
    },
}

# Roles that count as managers (live timers unless explicitly excluded).
MANAGER_ROLES = {
    "GM", "OM", "AGM", "RDM", "FOM", "EHK", "FOS", "GSM", "GSS",
}
NO_TIMERS_ROLES = {"HKS", "HOUSEKEEPER", "CHECKER", "MAINTENANCE"}

# Reporting pyramid: role -> direct superior role (owner decision:
# reports climb to the immediate superior; a step is skipped when the
# hotel has not enabled that role; GM sees everything).
SUPERIOR = {
    "HOUSEKEEPER": "HKS",
    "HKS": "EHK",
    "CHECKER": "EHK",
    "MAINTENANCE": "EHK",
    "EHK": "RDM",
    "FOS": "FOM",
    "GSS": "GSM",
    "GSM": "FOM",
    "FOM": "RDM",
    "RDM": "AGM",
    "AGM": "GM",
    "OM": "GM",
    "GM": None,
}


def title(role):
    return ROLES[role][0]


def scope(role):
    return ROLES[role][1]


def caps_for(role):
    return ROLE_CAPS.get(role, set())


def has_cap(role, cap):
    return cap in caps_for(role)


def sees_timers(role):
    return "timers.view" in caps_for(role)


def hotel_roles():
    return [k for k, (_, sc) in ROLES.items() if sc == "hotel"]


def superior_chain(role, enabled_roles):
    """Superiors of `role`, nearest first, skipping roles the hotel
    has not enabled. GM (when enabled) is always the final step."""
    chain = []
    cur = SUPERIOR.get(role)
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        if cur in enabled_roles:
            chain.append(cur)
        cur = SUPERIOR.get(cur)
    return chain
