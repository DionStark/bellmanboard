"""Interface languages: English and French (owner decision: no Russian
in the product).  Strings are written in English in the code and looked
up in the French dictionary; a missing entry falls back to English.

The current request's language lives in a thread-local, set by the web
layer from the account (or the sign-in page's choice).
"""
import threading

SUPPORTED = ("en", "fr")
DEFAULT = "en"
_local = threading.local()


def set_lang(lang):
    _local.lang = lang if lang in SUPPORTED else DEFAULT


def get_lang():
    return getattr(_local, "lang", DEFAULT)


def _(text):
    if get_lang() == "fr":
        return FR.get(text, text)
    return text


def t(lang, key):  # backwards-compatible helper
    return FR.get(key, key) if lang == "fr" else key


FR = {
    # frame and navigation
    "Hotel operations panel": "Panneau des opérations hôtelières",
    "Platform administration": "Administration de la plateforme",
    "Sign out": "Se déconnecter", "Sign in": "Se connecter",
    "Email": "Courriel", "Password": "Mot de passe",
    "Rooms": "Chambres", "Day": "Journée", "Floor plan": "Plan d'étage",
    "TV board": "Écran TV", "Alerts": "Alertes",
    "Repair tickets": "Tickets de réparation",
    "Guest requests": "Demandes des clients", "Supplies": "Fournitures",
    "Day log": "Journal du jour", "Handover": "Passation",
    "Room Inspections": "Inspections des chambres", "Photos": "Photos",
    "Reports": "Rapports", "Statistics": "Statistiques",
    "History": "Historique", "Staff": "Personnel",
    "Timesheet & payroll": "Feuilles de temps et paie",
    "Settings": "Paramètres", "Room stock": "Parc de chambres",
    "Announcements": "Annonces", "Lost & found": "Objets trouvés",
    "Planned maintenance": "Maintenance planifiée",
    "Incidents": "Incidents", "Rounds": "Rondes", "Minibar": "Minibar",
    "Profile": "Profil", "Our hotels": "Nos hôtels",
    "Operators": "Opérateurs", "System": "Système", "Errors": "Erreurs",
    "Hotels": "Hôtels", "Audit log": "Journal d'audit",
    "Mail queue": "File de courriels",
    # room states
    "Ready": "Prête", "To clean": "À nettoyer", "Cleaning": "Nettoyage",
    "Stayover": "Recouche", "Awaiting check": "En attente de contrôle",
    "DND": "NPD", "Out of sale": "Hors vente",
    "Check-out": "Départ", "Stayover, full service":
        "Recouche, service complet", "Arrival": "Arrivée",
    "Vacant clean": "Libre propre", "Occupied": "Occupée",
    "Urgent": "Urgent", "Do not disturb": "Ne pas déranger",
    "available for check-in": "disponible pour l'arrivée",
    "check-outs waiting": "départs en attente",
    "in progress now": "en cours", "waiting for a check":
        "en attente de contrôle", "do not disturb": "ne pas déranger",
    "blocked rooms": "chambres bloquées",
    "Rooms on the list": "Chambres sur la liste",
    "All buildings": "Tous les bâtiments", "All statuses": "Tous les statuts",
    "Showing %d of %d rooms": "%d chambres sur %d affichées",
    # actions
    "Start": "Commencer", "Finish": "Terminer", "Pass": "Valider",
    "Return": "Renvoyer", "Assign": "Assigner", "Save": "Enregistrer",
    "Add": "Ajouter", "Delete": "Supprimer", "Close": "Fermer",
    "Show": "Afficher", "Filter": "Filtrer", "Reset": "Réinitialiser",
    "Upload": "Téléverser", "Download": "Télécharger", "Send": "Envoyer",
    "Generate": "Générer", "Cancel": "Annuler", "Done": "Terminé",
    "Open": "Ouvrir", "Deactivate": "Désactiver", "Activate": "Activer",
    "Confirm": "Confirmer", "Mark read": "Marquer comme lu",
    "Unassigned": "Non assignée", "Nobody": "Personne",
    "Date": "Date", "From": "Du", "To": "Au", "Room": "Chambre",
    "Status": "Statut", "Assigned to": "Assignée à", "Note": "Note",
    "Title": "Titre", "Details": "Détails", "Name": "Nom",
    "Role": "Rôle", "Phone (WhatsApp)": "Téléphone (WhatsApp)",
    "Nothing here yet.": "Rien pour l'instant.",
    "Nothing found.": "Aucun résultat.",
    "Change password": "Changer le mot de passe",
    "Current password": "Mot de passe actuel",
    "New password": "Nouveau mot de passe",
    "Interface language": "Langue de l'interface",
    "Two-factor sign-in": "Connexion à deux facteurs",
    "Forgot your password?": "Mot de passe oublié ?",
    "Wrong email or password, or the account is not active.":
        "Courriel ou mot de passe incorrect, ou compte inactif.",
    "Something went wrong on our side. The error was recorded.":
        "Une erreur s'est produite de notre côté. Elle a été enregistrée.",
    "This page is not available.": "Cette page n'est pas disponible.",
    "Live timers": "Minuteries en direct",
    "Load the day": "Charger la journée",
    "Laundry": "Buanderie", "Public areas": "Espaces publics",
    "Within standard": "Dans la norme",
    "Average clean": "Nettoyage moyen",
    "Rooms cleaned": "Chambres nettoyées",
    "Vacation": "Congés", "Deputy": "Adjoint",
}


from .i18n_fr import FR_EXTRA  # noqa: E402

FR.update(FR_EXTRA)
