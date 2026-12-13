"""Hover help on the desktop (client remark via the owner, 12.12: "the
desktop design is not very clear -- when the mouse is over a tab, a bar
or a button, a small window should say in plain human words what it is
for").

One dictionary, keyed by the English words the interface already shows
(a menu section, a tab's path, a figure's label, a card's title), each
with an English and a French sentence.  The frame and the statistics
helpers look a label up here and, when there is an entry, put it in a
data-tip attribute; the CSS shows it as a small dark bubble after a
short pause, on a desktop with a mouse only.  No script: the panel
pages keep their strict CSP.  A label with no entry gets no bubble --
nothing breaks, so a missing text is a gap to fill, not a bug.
"""
from . import i18n

# ------------------------------------------------------------ the menu

SECTIONS = {
    "Today": (
        "What is happening in the hotel today: load the day, plan the "
        "housekeepers, guest requests, alerts and announcements.",
        "Ce qui se passe aujourd'hui : charger la journée, planifier les "
        "préposées, demandes des clients, alertes et annonces."),
    "Rooms": (
        "Every room and its status right now: ready, to clean, cleaning, "
        "stayover, do not disturb, out of order. Also the floor plan and "
        "lost & found.",
        "Chaque chambre et son statut en ce moment, le plan d'étage et "
        "les objets trouvés."),
    "Photos": (
        "Proof of the work: photos the housekeepers take, room checks "
        "by the supervisors and photo remarks sent to any department.",
        "Les preuves du travail : photos des préposées, inspections et "
        "remarques photo envoyées aux services."),
    "Repairs": (
        "Everything that is broken and being fixed: repair tickets, "
        "planned maintenance of equipment and the security rounds.",
        "Tout ce qui est brisé ou en réparation : billets, entretien "
        "planifié et rondes."),
    "Shift log": (
        "What each shift leaves for the next: the handover, the day log, "
        "incidents and the night audit.",
        "Ce que chaque quart laisse au suivant : passation, journal, "
        "incidents et audit de nuit."),
    "Stock": (
        "Supplies and linen: what is in stock, what is running low, "
        "what to buy, orders and requests from the floors.",
        "Fournitures et linge : stock, ce qui manque, achats, commandes "
        "et demandes des étages."),
    "People": (
        "The team: staff list, who works tomorrow, training, timesheets "
        "and pay.",
        "L'équipe : liste du personnel, horaire de demain, formation, "
        "feuilles de temps et paie."),
    "Statistics": (
        "Numbers over a period: how fast and how well rooms are cleaned, "
        "each person's results, rooms, repairs and operations.",
        "Les chiffres d'une période : vitesse et qualité du ménage, "
        "résultats de chacun, chambres, réparations."),
    "Reports": (
        "Ready-made reports for a day or a period, sent automatically "
        "every morning, plus the history of every change.",
        "Rapports prêts pour une journée ou une période, envoyés chaque "
        "matin, et l'historique des changements."),
    "Settings": (
        "How this hotel works: cleaning standards in minutes, who reports "
        "to whom, vacations and hotel details.",
        "Le fonctionnement de l'hôtel : normes de ménage, hiérarchie, "
        "vacances et coordonnées."),
    "Profile": (
        "Your own account: password, interface language and "
        "notifications on this device.",
        "Votre compte : mot de passe, langue et notifications sur cet "
        "appareil."),
    "Chain": (
        "All hotels of the chain: connect a new hotel and manage the "
        "people who run the platform.",
        "Tous les hôtels de la chaîne : connecter un hôtel et gérer les "
        "opérateurs."),
    "System": (
        "The technical side: errors, checks of each hotel and the "
        "service journal. For the site owner.",
        "Le côté technique : erreurs, vérifications et journal de "
        "service. Pour le propriétaire du site."),
}

ZONES = {
    "Work now": ("The daily work of the hotel.",
                 "Le travail quotidien de l'hôtel."),
    "Supplies and people": ("What the work needs: stock and the team.",
                            "Ce qu'il faut pour travailler."),
    "Analysis": ("Looking back: numbers and reports.",
                 "Regarder en arrière : chiffres et rapports."),
    "Setup": ("Settings and your account.", "Réglages et votre compte."),
}

# ------------------------------------------------- tabs inside a section

TABS = {
    "/day": ("Load today's rooms from the PMS file or by hand, and see "
             "the day's plan.",
             "Charger les chambres du jour et voir le plan."),
    "/plans": ("Who cleans which rooms today, in what order. The system "
               "plans it; you can move a room by hand.",
               "Qui nettoie quelles chambres, dans quel ordre."),
    "/guest-requests": ("Requests from guests (towels, pillows, a fix) "
                        "and who is answering them.",
                        "Les demandes des clients et qui y répond."),
    "/alerts": ("Things that need a manager now: a late room, a long "
                "pause, a missed check.",
                "Ce qui demande un gestionnaire maintenant."),
    "/announcements": ("Messages to the whole team or one department.",
                       "Messages à toute l'équipe ou à un service."),
    "/rooms": ("The board: every room as a coloured tile with its status "
               "right now.",
               "Le tableau : chaque chambre et son statut."),
    "/floorplan": ("The same rooms drawn floor by floor, as in the "
                   "building.",
                   "Les chambres étage par étage."),
    "/hk-setup": ("Housekeeping rules: hours, breaks, laundry checklist "
                  "and public area zones.",
                  "Règles de l'entretien ménager : heures, pauses, "
                  "buanderie, zones."),
    "/lost-found": ("Things guests left behind, where they are kept and "
                    "who took them back.",
                    "Objets oubliés par les clients."),
    "/photos": ("Photos taken during cleaning, by day, room and "
                "housekeeper.",
                "Photos prises pendant le ménage."),
    "/room-inspections": ("Room checks by supervisors, including random "
                          "spot checks, and rooms sent back.",
                          "Inspections des chambres et chambres "
                          "renvoyées."),
    "/remarks": ("A photo with a comment, sent to any department, "
                 "until somebody fixes it.",
                 "Une photo avec un commentaire, envoyée à un service."),
    "/tickets": ("Everything reported broken and its progress until "
                 "fixed.",
                 "Tout ce qui est signalé brisé, jusqu'à la "
                 "réparation."),
    "/maintenance-plan": ("Regular checks of equipment (boiler, lifts, "
                          "AC) and when each is due.",
                          "Entretien régulier de l'équipement."),
    "/rounds": ("Walks around the building on a fixed route, with "
                "what was found.",
                "Rondes dans le bâtiment."),
    "/handover": ("What one shift hands to the next: open rooms, "
                  "requests, repairs and comments.",
                  "Ce qu'un quart passe au suivant."),
    "/day-log": ("Everything important that happened today, in time "
                 "order.",
                 "Tout ce qui s'est passé aujourd'hui."),
    "/incidents": ("Noise, accidents, complaints and anything unusual, "
                   "with what was done.",
                   "Bruit, accidents, plaintes et ce qui a été fait."),
    "/night-audit": ("The night auditor's checklist that closes the "
                     "business day.",
                     "La liste de l'auditeur de nuit."),
    "/supplies": ("What is in stock now and the minimum to keep.",
                  "Le stock et le minimum à garder."),
    "/supplies/requests": ("What the floors asked the storekeeper for.",
                           "Ce que les étages ont demandé."),
    "/supplies/purchase": ("What is below the minimum and should be "
                           "bought.",
                           "Ce qu'il faut acheter."),
    "/supplies/orders": ("Orders sent to suppliers and whether they "
                         "arrived.",
                         "Commandes aux fournisseurs."),
    "/supplies/count": ("Count the stock by hand and correct the "
                        "numbers.",
                        "Compter le stock et corriger."),
    "/supplies/suppliers": ("Who you buy from and how to reach them.",
                            "Vos fournisseurs."),
    "/room-stock": ("What every room should have: towels, minibar, "
                    "amenities.",
                    "Ce que chaque chambre doit contenir."),
    "/staff": ("Everybody who works here, their role and login.",
               "Tout le personnel, rôle et accès."),
    "/staffing": ("Who works tomorrow and how many housekeepers the "
                  "rooms need.",
                  "Qui travaille demain."),
    "/training": ("New people and who trains them.",
                  "Nouveaux employés et formateurs."),
    "/timesheets": ("Hours worked and overtime, with corrections.",
                    "Heures travaillées et heures supplémentaires."),
    "/payroll": ("Hours and pay for a period.",
                 "Heures et paie d'une période."),
    "/stats": ("The main numbers of the period at a glance, compared "
               "with the period before.",
               "Les chiffres principaux de la période."),
    "/stats/team": ("One score for the whole team by day, and what it "
                    "is made of.",
                    "Une note pour toute l'équipe, par jour."),
    "/stats/housekeepers": ("Every housekeeper side by side; click a "
                            "name for her own page.",
                            "Chaque préposée; cliquez sur un nom."),
    "/stats/rooms": ("Room by room: how often cleaned, how long, sent "
                     "back, repairs.",
                     "Chambre par chambre."),
    "/stats/ops": ("Ready by check-in, lateness, remarks, supplies and "
                   "repairs across the hotel.",
                   "Prêt à l'arrivée, retards, remarques, fournitures."),
    "/stats/maintenance": ("Repairs: how many, how fast, and by whom.",
                           "Réparations : combien, vitesse, par qui."),
    "/reports": ("Ready-made reports to open, print or send, and the "
                 "daily ones that go out by themselves.",
                 "Rapports prêts à ouvrir ou envoyer."),
    "/history": ("Every change in the system: who, what and when.",
                 "Chaque changement : qui, quoi, quand."),
    "/settings": ("How this hotel works: standards, hierarchy, "
                  "vacations.",
                  "Le fonctionnement de l'hôtel."),
    "/profile": ("Your password, language and notifications.",
                 "Mot de passe, langue, notifications."),
    "/admin/hotels": ("All hotels on the platform.",
                      "Tous les hôtels de la plateforme."),
    "/admin/connect": ("Add a new hotel step by step: rooms, floors, "
                       "people.",
                       "Ajouter un hôtel étape par étape."),
    "/admin/operators": ("People who run the platform itself.",
                         "Les opérateurs de la plateforme."),
}

# --------------------------------------------------- the top bar

TOPBAR = {
    "logo": ("Back to the start page of your workspace.",
             "Retour à la page d'accueil."),
    "bell": ("Notifications: new requests, alerts and messages for you.",
             "Notifications : demandes, alertes et messages."),
    "phone": ("Open the phone version of the panel in this window.",
              "Ouvrir la version téléphone."),
    "hotel": ("The hotel you are working in.",
              "L'hôtel où vous travaillez."),
    "signout": ("Leave the panel on this computer.",
                "Quitter le panneau sur cet ordinateur."),
    "back": ("Go back to the previous level.",
             "Revenir au niveau précédent."),
    "calendar": ("Pick any dates: tap the first day, then the last.",
                 "Choisir des dates : premier jour, puis dernier."),
}

# --------------------------------------- figures and cards (by label)

LABELS = {
    # statistics figures
    "Rooms cleaned": ("How many rooms were cleaned in the period.",
                      "Nombre de chambres nettoyées."),
    "Average clean": ("Average minutes one room took to clean.",
                      "Minutes moyennes par chambre."),
    "Within standard": ("Share of rooms cleaned no slower than the "
                        "hotel's standard time.",
                        "Part des chambres faites dans le temps "
                        "standard."),
    "Rooms per cleaning hour": (
        "Rooms done per hour actually spent cleaning (pauses not "
        "counted).",
        "Chambres par heure de ménage réel."),
    "Rooms per hour worked": (
        "Rooms done per hour of the whole shift, pauses included.",
        "Chambres par heure de quart, pauses comprises."),
    "Useful time": ("Part of the shift spent cleaning or on other real "
                    "work, not waiting or walking between rooms.",
                    "Part du quart passée à travailler."),
    "Returned rooms": ("Rooms a checker sent back to be cleaned again.",
                       "Chambres renvoyées par l'inspecteur."),
    "Sent back by checks": ("Rooms a checker sent back to be cleaned "
                            "again.",
                            "Chambres renvoyées par l'inspecteur."),
    "Time against standard": (
        "100 % means exactly the standard time; above 100 % is faster.",
        "100 % = temps standard; plus = plus rapide."),
    "Speed against standard": (
        "100 % means exactly the standard time; above 100 % is faster.",
        "100 % = temps standard; plus = plus rapide."),
    "Hours worked": ("Hours on shift in the period.",
                     "Heures en quart."),
    "Helped others": ("Minutes spent helping colleagues in their rooms.",
                      "Minutes d'aide aux collègues."),
    "Between rooms": ("Time between finishing one room and starting the "
                      "next.",
                      "Temps entre deux chambres."),
    "Breaks": ("Breaks taken, as recorded.", "Pauses prises."),
    "Longest pause": ("The longest wait between two rooms and where it "
                      "happened.",
                      "La plus longue attente entre deux chambres."),
    "Team efficiency": ("One score from 0 to 100 % for the whole team: "
                        "speed, quality, repairs, rooms in service.",
                        "Une note de 0 à 100 % pour l'équipe."),
    "Repairs": ("Repair tickets opened in the period.",
                "Billets de réparation ouverts."),
    "Repairs closed": ("Repair tickets fixed and closed.",
                       "Billets réparés et fermés."),
    "Out of order": ("Rooms that could not be sold because of a repair.",
                     "Chambres hors service."),
    "Room-nights out of order": (
        "Nights lost: each room out of order counts once per night.",
        "Nuits perdues à cause des chambres hors service."),
    "Lost revenue": ("Money not earned because rooms were out of order.",
                     "Revenu perdu à cause des chambres hors service."),
    "Ready by check-in": ("Share of arriving guests whose room was ready "
                          "in time.",
                          "Part des chambres prêtes à l'arrivée."),
    "Not ready at check-in": ("Arrivals whose room was not ready in "
                              "time.",
                              "Arrivées dont la chambre n'était pas "
                              "prête."),
    "Late for check-in": ("Arrivals whose room was not ready in time.",
                          "Arrivées dont la chambre n'était pas prête."),
    "Time to ready": ("How long from the guest leaving to the room being "
                      "ready again.",
                      "Du départ du client à la chambre prête."),
    "Passed the check first time": (
        "Rooms the checker accepted without sending back.",
        "Chambres acceptées du premier coup."),
    "Photo remarks": ("Problems sent with a photo to a department.",
                      "Problèmes envoyés avec une photo."),
    "Time to fix a remark": ("How long a photo remark stayed open.",
                             "Durée d'une remarque photo."),
    "Planned maintenance on time": (
        "Share of equipment checks done by their due date.",
        "Part de l'entretien fait à temps."),
    "Repeat failures": ("The same thing broken again in the same room.",
                        "La même panne de nouveau."),
    "Rooms with repeat problems": (
        "Rooms where the same thing breaks again and again.",
        "Chambres avec pannes répétées."),
    "Overtime": ("Hours above the planned shift.",
                 "Heures au-delà du quart prévu."),
    "Productive hours per person": (
        "Hours of real work per person, pauses not counted.",
        "Heures de travail réel par personne."),
    "Rooms per person": ("Rooms cleaned per housekeeper per day.",
                         "Chambres par préposée par jour."),
    "Cleaning cost per occupied room": (
        "Housekeeping pay divided by occupied rooms.",
        "Coût du ménage par chambre occupée."),
    "Occupied rooms cleaned": ("Rooms with guests that were serviced.",
                               "Chambres occupées nettoyées."),
    "DND rooms not serviced": (
        "Rooms not cleaned because the guest asked not to be disturbed.",
        "Chambres non faites à cause de « Ne pas déranger »."),
    "DND left": ("Rooms still on Do Not Disturb.",
                 "Chambres encore en « Ne pas déranger »."),
    "Items below par": ("Stock items under their minimum.",
                        "Articles sous le minimum."),
    "Housekeepers needed": ("How many housekeepers the rooms need, from "
                            "the standards.",
                            "Préposées nécessaires selon les normes."),
    "Housekeepers working": ("Housekeepers planned to work.",
                             "Préposées prévues."),
    "Rooms to clean": ("Rooms that need cleaning that day.",
                       "Chambres à nettoyer."),
    "Cleaned most": ("Who cleaned the most rooms.",
                     "Qui a nettoyé le plus de chambres."),
    "Sent back most": ("Whose rooms were sent back most often.",
                       "Chambres le plus souvent renvoyées."),
    "Slowest on average": ("Who takes the longest per room.",
                           "Le plus lent en moyenne."),
    # cards
    "Team efficiency by day": (
        "The team score day by day; the dashed line is the period "
        "average. Hover a point for the day.",
        "La note de l'équipe par jour; pointillé = moyenne."),
    "Team productivity": ("Rooms per cleaning hour, day by day.",
                          "Chambres par heure de ménage, par jour."),
    "Rating": ("Housekeepers from best to weakest in the period.",
               "Les préposées de la meilleure à la plus faible."),
    "Cleans by type": ("Check-outs, stayovers and arrivals cleaned.",
                       "Départs, recouches et arrivées."),
    "The shift, day by day": (
        "Each bar is one shift. Colours: green cleaning, blue other work, "
        "yellow between rooms, red long pauses, grey breaks. Hover a "
        "piece to see what it was.",
        "Chaque barre est un quart. Survolez une partie pour la voir."),
    "Day by day": ("The same figures for each day, newest first.",
                   "Les mêmes chiffres par jour."),
    "Longest pauses between rooms": (
        "The longest waits between two rooms, with the time and the "
        "rooms.",
        "Les plus longues attentes entre deux chambres."),
    "Rooms by type": ("What kind of rooms this person cleaned.",
                      "Types de chambres nettoyées."),
    "What makes the score": (
        "The parts of the team score; the weakest is first.",
        "Les parties de la note; la plus faible d'abord."),
    "How it is counted": ("How the team score is calculated.",
                          "Comment la note est calculée."),
    "Work on the board": (
        "Who is cleaning which room now. The system plans it; assigning "
        "a room by hand pins it to that person.",
        "Qui nettoie quelle chambre maintenant."),
    "Rooms for the day": ("The rooms loaded for this day and their type.",
                          "Les chambres chargées pour la journée."),
    "PMS file": ("Upload the day's file from your hotel system (PMS).",
                 "Téléverser le fichier du système hôtelier."),
    "Report archive": ("Every report built so far; open any day again.",
                       "Tous les rapports déjà faits."),
    "Executive daily brief": ("One page for the GM: the day in numbers.",
                              "Une page pour le directeur."),
    "Cleaning standards": (
        "Minutes a room of each type should take. All speed figures "
        "compare with these.",
        "Minutes par type de chambre; base de toutes les vitesses."),
    "Who reports to whom": ("The hierarchy: who manages whom.",
                            "La hiérarchie."),
    "Random spot checks": (
        "The system picks rooms at random for a supervisor to check.",
        "Le système choisit des chambres au hasard à inspecter."),
    "Rooms that break most often": ("Rooms with the most repairs.",
                                    "Chambres avec le plus de pannes."),
    "Use of supplies": ("What was taken from stock in the period.",
                        "Ce qui a été pris du stock."),
    "Remarks by department": ("Photo remarks for each department.",
                              "Remarques photo par service."),
    "Time to close a repair": ("How long repairs took, from report to "
                               "fixed.",
                               "Durée des réparations."),
    "Technicians": ("Each technician's repairs and speed.",
                    "Les réparations de chaque technicien."),
    "Purchase list": ("Items below the minimum, ready to order.",
                      "Articles sous le minimum, à commander."),
    "Requests from the floors": ("What housekeepers asked from the "
                                 "store.",
                                 "Ce que les préposées ont demandé."),
}

_ALL = {}
for _table in (SECTIONS, ZONES, LABELS):
    _ALL.update(_table)
_REVERSE = {}


def _pick(pair):
    return pair[1] if i18n.get_lang() == "fr" else pair[0]


def tip(label):
    """The help for a label as shown on screen (English or already
    translated), or ''."""
    if not label:
        return ""
    if label in _ALL:
        return _pick(_ALL[label])
    if not _REVERSE:
        _REVERSE.update({i18n.FR.get(k, k): k for k in _ALL})
    key = _REVERSE.get(label)
    return _pick(_ALL[key]) if key else ""


def tab(path):
    return _pick(TABS[path]) if path in TABS else ""


def top(key):
    return _pick(TOPBAR[key]) if key in TOPBAR else ""


def attr(text, cls=""):
    """' data-tip="…"' (escaped) or '' -- ready to drop into a tag."""
    if not text:
        return ""
    from html import escape
    return ' data-tip="%s"%s' % (escape(text, quote=True),
                                 ' data-tip-at="%s"' % cls if cls else "")
