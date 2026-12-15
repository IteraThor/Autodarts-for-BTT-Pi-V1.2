"""Screen language. Every text on screen passes through tr(); English is the source.

A text is looked up whole first. Texts put together from parts ("501  ·  Double out  ·  First to 3 legs")
are translated part by part, and texts with a number or a name in them ("Updated to 1.0.1.") by the
patterns at the end. Darts words that German players use in English stay English (Leg, Set, Bust, Checkout).
New text on screen: add it to DE as "English text": "Deutscher Text"."""
import re
from typing import Callable, Dict, List, Tuple

LANGUAGES = {"en": "English", "de": "Deutsch"}

DE: Dict[str, str] = {
    # start screen and sign-in
    "New match": "Neues Match",
    "Start": "Start",
    "Settings": "Einstellungen",
    "Other games: start them on your phone - this screen follows along.":
        "Andere Spiele: am Handy starten, hier läuft es mit.",
    "Connect to Autodarts to start a match": "Mit Autodarts verbinden, um ein Match zu starten",
    "No connection": "Keine Verbindung",
    "Check the network or try again": "Netzwerk prüfen oder erneut versuchen",
    "Try again": "Erneut versuchen",
    "Sign in again": "Neu anmelden",
    "Not signed in": "Nicht angemeldet",
    "Sign in to start matches": "Anmelden, um Matches zu starten",
    "Sign in": "Anmelden",
    "Sign in to Autodarts": "Bei Autodarts anmelden",
    "Scan with your phone": "Mit dem Handy scannen",
    "Code": "Code",
    "Or sign in here": "Oder hier anmelden",
    "Username or email": "Benutzername oder E-Mail",
    "Autodarts username or email": "Autodarts-Benutzername oder E-Mail",
    "Password": "Passwort",
    "Password for": "Passwort für",
    "Tap to type": "Zum Tippen antippen",
    "The password is not stored": "Das Passwort wird nicht gespeichert",
    "Signing in ...": "Anmelden ...",
    "Signed in": "Angemeldet",
    "Signed out": "Abgemeldet",
    "Sign-in renewed": "Anmeldung erneuert",
    "Signed in with username and password": "Mit Benutzername und Passwort angemeldet",
    "Username or password incorrect": "Benutzername oder Passwort falsch",
    "This account cannot sign in here - use the QR code": "Dieses Konto kann sich hier nicht anmelden - QR-Code nutzen",
    "Autodarts sign-in service unavailable": "Autodarts-Anmeldung gerade nicht erreichbar",
    "Signed out by Autodarts - please sign in again": "Von Autodarts abgemeldet - bitte neu anmelden",
    "Autodarts no longer accepts the login - showing the sign-in screen":
        "Autodarts nimmt die Anmeldung nicht mehr an - bitte neu anmelden",
    "Which board is this?": "Welches Board ist das?",
    "Choose board": "Board wählen",
    "Board changed": "Board gewechselt",
    "No board on this account": "Kein Board in diesem Konto",

    # connection states
    "Starting ...": "Startet ...",
    "Connecting ...": "Verbinde ...",
    "Connecting": "Verbinde",
    "Online": "Online",
    "Offline": "Offline",
    "Waiting for the network": "Warte auf das Netzwerk",
    "No connection to Autodarts": "Keine Verbindung zu Autodarts",
    "Could not reach Autodarts": "Autodarts nicht erreichbar",
    "Not connected to Autodarts yet": "Noch nicht mit Autodarts verbunden",
    "Could not reach the board": "Board nicht erreichbar",
    "Demo": "Demo",
    "Demo board": "Demo-Board",
    "Throw": "Werfen",
    "Takeout": "Darts ziehen",
    "Takeout in progress": "Darts ziehen",
    "Stopped": "Gestoppt",
    "Calibrating": "Kalibriert",

    # players
    "Players": "Spieler",
    "In this match": "In diesem Match",
    "Add": "Hinzufügen",
    "+ New player": "+ Neuer Spieler",
    "+ Bot": "+ Bot",
    "Recent": "Zuletzt",
    "You": "Du",
    "Me": "Ich",
    "Guest": "Gast",
    "Bot": "Bot",
    "fast": "schnell",
    "Level": "Level",
    "Speed": "Tempo",
    "Realistic speed": "Realistisches Tempo",
    "Fast throws": "Schnelle Würfe",
    "Throws first": "Wirft zuerst",
    "Remove": "Entfernen",
    "Done": "Fertig",
    "Change name": "Namen ändern",
    "Player name": "Spielername",
    "That name is already playing": "Dieser Name spielt schon mit",
    "Add at least one person": "Mindestens eine Person hinzufügen",
    "Add players on the right": "Spieler rechts hinzufügen",
    "No players yet": "Noch keine Spieler",
    "Full": "Voll",
    "players": "Spieler",
    "Start match": "Match starten",
    "Starting the match ...": "Match startet ...",
    "No connection - the match did not start": "Keine Verbindung - das Match ist nicht gestartet",
    "Game on!": "Game on!",

    # match settings
    "Match settings": "Match-Einstellungen",
    "Score": "Punkte",
    "First to": "First to",
    "+ Sets": "+ Sets",
    "Sets": "Sets",
    "In": "In",
    "Out": "Out",
    "Straight": "Straight",
    "Double": "Double",
    "Master": "Master",
    "Bull-off": "Ausbullen",
    "None": "Keins",
    "Normal": "Normal",
    "PDC": "PDC",
    "No bull-off": "Ohne Ausbullen",
    "PDC bull-off": "PDC-Ausbullen",
    "Bull": "Bull",
    "Max rounds": "Max. Runden",
    "Off": "Aus",
    "Official": "Offiziell",

    # in a match
    "BUST": "BUST",
    "Remove darts": "Darts ziehen",
    "Undo": "Rückgängig",
    "Next player": "Nächster Spieler",
    "Reset board": "Zurücksetzen",
    "Calibrate": "Kalibrieren",
    "End match": "Match beenden",
    "Tap again to END the match": "Nochmal tippen, um das Match zu BEENDEN",
    "Match ended": "Match beendet",
    "No match running": "Kein Match läuft",
    "Board reset": "Board zurückgesetzt",
    "Reset failed": "Zurücksetzen fehlgeschlagen",
    "Calibrating board ...": "Board wird kalibriert ...",
    "Calibration failed": "Kalibrieren fehlgeschlagen",
    "Game shot and the match": "Game Shot und Match",
    "Match": "Match",

    # fixing a dart
    "Dart": "Dart",
    "Camera read": "Kamera erkannte",
    "No dart yet": "Noch kein Dart",
    "Cancel": "Abbrechen",
    "Single": "Single",
    "Triple": "Triple",
    "Miss": "Daneben",

    # keyboard
    "Tap again": "Nochmal tippen",

    # settings
    "Back": "Zurück",
    "Autodarts account": "Autodarts-Konto",
    "Sign out": "Abmelden",
    "Change board": "Board wechseln",
    "Network": "Netzwerk",
    "Wi-Fi networks": "WLAN-Netze",
    "Disconnect": "Trennen",
    "Disconnecting ...": "Trenne ...",
    "Cable": "Kabel",
    "Searching ...": "Suche ...",
    "Not connected": "Nicht verbunden",
    "Time": "Uhrzeit",
    "Not checked": "Nicht geprüft",
    "Checking ...": "Prüfe ...",
    "Correct": "Stimmt",
    "Off by": "Abweichung",
    "Sync time now": "Zeit jetzt abgleichen",
    "Syncing ...": "Gleiche ab ...",
    "Time synced": "Zeit abgeglichen",
    "Time is correct": "Die Zeit stimmt",
    "Could not set the time": "Zeit konnte nicht gestellt werden",
    "No internet to check the time": "Kein Internet zum Prüfen der Zeit",
    "Language & power": "Sprache & Strom",
    "Energy": "Energie",
    "Restart": "Neustart",
    "Shut down": "Ausschalten",
    "Restarting ...": "Startet neu ...",
    "Shutting down ...": "Schaltet aus ...",
    "Quit": "Beenden",
    "Look": "Design",
    "Sapphire": "Saphir",
    "Jade": "Jade",
    "Amethyst": "Amethyst",
    "Light / dark": "Hell / dunkel",
    "Dark": "Dunkel",
    "Light": "Hell",
    "By time": "Nach Uhrzeit",
    "By time: light from 7:00, dark from 19:00. Idle starts after this long without a tap or a dart;":
        "Nach Uhrzeit: hell ab 7:00, dunkel ab 19:00. Ruhe beginnt nach dieser Zeit ohne Tippen oder Dart;",
    "a tap or a dart wakes the screen, the first tap only wakes it.":
        "Tippen oder ein Dart weckt den Bildschirm, das erste Tippen weckt nur.",
    "Software": "Software",
    "Update ready": "Update bereit",
    "Not allowed yet - run setup-power.sh on the Pi": "Noch nicht erlaubt - setup-power.sh auf dem Pi ausführen",
    "Only on the Pi": "Nur auf dem Pi",
    "Needs administrator rights on this PC": "Braucht Administratorrechte auf diesem PC",

    # Wi-Fi
    "Refresh": "Aktualisieren",
    "Connected": "Verbunden",
    "Saved": "Gespeichert",
    "No networks found": "Keine Netze gefunden",
    "No Wi-Fi adapter": "Kein WLAN-Adapter",
    "Wi-Fi disconnected": "WLAN getrennt",
    "Wrong password": "Falsches Passwort",
    "A Wi-Fi password has at least 8 characters": "Ein WLAN-Passwort hat mindestens 8 Zeichen",
    "Could not disconnect": "Trennen fehlgeschlagen",
    "Could not forget it": "Konnte es nicht vergessen",
    "Not allowed to change Wi-Fi": "WLAN darf nicht geändert werden",

    # energy
    "Idle after": "Ruhe nach",
    "Idle screen": "Ruhebild",
    "In a match": "Im Match",
    "1 min": "1 Min.",
    "5 min": "5 Min.",
    "15 min": "15 Min.",
    "30 min": "30 Min.",
    "Never": "Nie",
    "Dimmed": "Gedimmt",
    "Big clock": "Große Uhr",
    "Black": "Schwarz",
    "Stay bright": "Hell bleiben",
    "Go idle too": "Auch ruhen",
    "Idle starts after this long without a tap or a dart. A tap or a dart wakes the screen;":
        "Ruhe beginnt nach dieser Zeit ohne Tippen oder Dart. Tippen oder ein Dart weckt den Bildschirm;",
    "the first tap only wakes it. The screen's own light stays on: idle is easier on the eyes.":
        "das erste Tippen weckt nur. Das Licht des Bildschirms bleibt an: Ruhe schont die Augen.",
    "Show idle screen now": "Ruhebild jetzt zeigen",

    # board software
    "Board software": "Board-Software",
    "Installed": "Installiert",
    "SD card image": "SD-Karten-Image",
    "Version": "Version",
    "is ready": "ist bereit",
    "needs a newer SD card image": "braucht ein neueres SD-Karten-Image",
    "Flash the newest image from GitHub to get it.": "Das neueste Image von GitHub aufspielen, um sie zu bekommen.",
    "The scoreboard restarts once (about 20 seconds).": "Das Scoreboard startet einmal neu (etwa 20 Sekunden).",
    "Downloading version": "Lade Version",
    "Installing version": "Installiere Version",
    "Please wait, this takes a minute.": "Bitte warten, das dauert eine Minute.",
    "Please wait": "Bitte warten",
    "The scoreboard comes back by itself.": "Das Scoreboard kommt von selbst wieder.",
    "Starting the update ...": "Update startet ...",
    "Checking for updates ...": "Suche nach Updates ...",
    "Could not check for updates": "Konnte nicht nach Updates suchen",
    "Up to date": "Aktuell",
    "Not checked yet": "Noch nicht geprüft",
    "Check now": "Jetzt prüfen",
    "Update to": "Update auf",
    "Tap again to update": "Nochmal tippen zum Updaten",
    "Last checked": "Zuletzt geprüft",
    "No updates published yet.": "Noch keine Updates veröffentlicht.",
    "The board is not online.": "Das Board ist nicht online.",
    "The update stopped.": "Das Update wurde abgebrochen.",
}

_DAYS = dict(zip("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
                 "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag".split()))
_MONTHS = dict(zip("January February March April May June July August September October November December".split(),
                   "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()))


def _legs(n: str, word: str) -> str:
    return f"{n} {word.capitalize()}"


# Texts with a number or a name in them: (pattern, German). \1, \2 ... are the parts kept from the English.
DE_PATTERNS: List[Tuple[str, object]] = [
    (r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (\d+) (\w+)",
     lambda m: f"{_DAYS[m[1]]}, {int(m[2])}. {_MONTHS.get(m[3], m[3])}"),
    (r"First to (\d+) (leg|set)s?", lambda m: f"First to {m[1]} {'Leg' if m[1] == '1' else 'Legs'}"
     if m[2] == "leg" else f"First to {m[1]} {'Set' if m[1] == '1' else 'Sets'}"),
    (r"(\d+) (leg|set)s?", lambda m: f"{m[1]} {m[2].capitalize()}{'' if m[1] == '1' else 's'}"),
    (r"(Legs|Sets|Leg|Set|Round) (\d+)", lambda m: f"{ {'Round': 'Runde'}.get(m[1], m[1]) } {m[2]}"),
    (r"(\d+) rounds", r"\1 Runden"),
    (r"(Straight|Double|Master) (in|out)", lambda m: f"{m[1]} {m[2].capitalize()}"),
    (r"Bull (\S+)", r"Bull \1"),
    (r"Bot (\d+)", r"Bot \1"),
    (r"Bot Level (\d+)", r"Bot Level \1"),
    (r"average (\d+)", r"Schnitt \1"),
    (r"Player (\d+)", r"Spieler \1"),
    (r"Version (\S+) needs a newer SD card image\.?", r"Version \1 braucht ein neueres SD-Karten-Image."),
    (r"Updated to (\S+)\.", r"Auf \1 aktualisiert."),
    (r"Update to (\S+) did not work: back on (\S+)\.", r"Update auf \1 hat nicht geklappt: zurück auf \2."),
    (r"Update to (\S+) did not work\.", r"Update auf \1 hat nicht geklappt."),
    (r"Reason: the scoreboard did not start\.", "Grund: das Scoreboard ist nicht gestartet."),
    (r"Reason: the setup portal did not start\.", "Grund: die Einrichtungsseite ist nicht gestartet."),
    (r"Reason: (.*)", r"Grund: \1"),
    (r"The update server answered with error (\d+)\.", r"Der Update-Server meldet Fehler \1."),
    (r"Could not check \((.*)\)\.?", r"Konnte nicht prüfen (\1)."),
    (r"Connected to (.+)", r"Verbunden mit \1"),
    (r"Could not connect to (.+)", r"Keine Verbindung zu \1"),
    (r"Forgot (.+)", r"\1 vergessen"),
    (r"Failed: (.+)", r"Fehlgeschlagen: \1"),
    (r"Correction failed: (.+)", r"Korrektur fehlgeschlagen: \1"),
    (r"Could not start: (.+)", r"Start fehlgeschlagen: \1"),
    (r"Could not start the updater: (.+)", r"Update konnte nicht starten: \1"),
    (r"Could not end the match: (.+)", r"Match konnte nicht beendet werden: \1"),
    (r"Sign-in failed \((.+)\)", r"Anmeldung fehlgeschlagen (\1)"),
    (r"(.+) failed: (.+)", r"\1 fehlgeschlagen: \2"),
]

_TABLES = {"de": DE}
_PATTERNS: Dict[str, List[Tuple["re.Pattern", object]]] = {
    "de": [(re.compile(p), r) for p, r in DE_PATTERNS]}
_cache: Dict[Tuple[str, str], str] = {}
current = "en"


def set_language(code: str) -> None:
    global current
    current = code if code in LANGUAGES else "en"


def _translate(s: str, table: Dict[str, str], patterns) -> str:
    if s in table:
        return table[s]
    if "  ·  " in s:  # "501  ·  Double out  ·  First to 3 legs": part by part
        return "  ·  ".join(_translate(part, table, patterns) for part in s.split("  ·  "))
    for rx, rep in patterns:
        m = rx.fullmatch(s)
        if m:
            return rep(m) if callable(rep) else m.expand(rep)
    return s


def tr(s: str) -> str:
    if current == "en" or not s:
        return s
    key = (current, s)
    out = _cache.get(key)
    if out is None:
        out = _translate(s, _TABLES.get(current, {}), _PATTERNS.get(current, []))
        if len(_cache) < 2000:  # the clock and scores make new texts all the time: keep it bounded
            _cache[key] = out
    return out
