"""Interface languages: English and French only (owner decision:
no Russian in the product).  Keys fall back to English."""

SUPPORTED = ("en", "fr")
DEFAULT = "en"

STRINGS = {
    "en": {
        "rooms": "Rooms", "day": "Day", "photos": "Photos",
        "history": "History", "profile": "Profile",
        "statistics": "Statistics",
        "tickets": "Repair tickets", "guest_requests": "Guest requests",
        "supplies": "Supplies", "day_log": "Day log",
        "handover": "Handover", "inspections": "Room Inspections",
        "reports": "Reports", "staff": "Staff", "settings": "Settings",
        "announcements": "Announcements", "lost_found": "Lost & found",
        "hotels": "Our hotels", "tech": "Technical",
        "room_stock": "Room stock", "sign_out": "Sign out",
        "sign_in": "Sign in", "email": "Email", "password": "Password",
    },
    "fr": {
        "rooms": "Chambres", "day": "Jour", "photos": "Photos",
        "history": "Historique", "profile": "Profil",
        "statistics": "Statistiques",
        "tickets": "Tickets de réparation",
        "guest_requests": "Demandes des clients",
        "supplies": "Fournitures", "day_log": "Journal du jour",
        "handover": "Passation", "inspections": "Inspections des chambres",
        "reports": "Rapports", "staff": "Personnel",
        "settings": "Paramètres", "announcements": "Annonces",
        "lost_found": "Objets trouvés", "hotels": "Nos hôtels",
        "tech": "Technique", "room_stock": "Parc de chambres",
        "sign_out": "Se déconnecter", "sign_in": "Se connecter",
        "email": "Courriel", "password": "Mot de passe",
    },
}


def t(lang, key):
    if lang not in SUPPORTED:
        lang = DEFAULT
    return STRINGS.get(lang, {}).get(key) or STRINGS[DEFAULT].get(key, key)
