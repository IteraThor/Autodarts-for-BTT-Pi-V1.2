<p align="center">
  <a href="https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases"><img src="assets/title.webp" width="100%" alt="BTT × Autodarts by IteraThor"></a>
</p>

<p align="center"><a href="README.md">English</a> · <b>Deutsch</b></p>

<h1 align="center">Autodarts auf dem BTT Pi V1.2</h1>

<p align="center">
  Betreibe dein <a href="https://autodarts.io">Autodarts</a>-Board mit einem <b>BIGTREETECH Pi V1.2</b>.<br>
  Eine Datei flashen, am Handy einrichten, spielen. Ganz ohne Computerkenntnisse.
</p>

<p align="center">
  <a href="https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases"><img src="https://img.shields.io/github/v/release/IteraThor/Autodarts-for-BTT-Pi-V1.2?style=for-the-badge&label=Version&labelColor=0b1428&color=2563eb" alt="Neueste Version"></a>
  <a href="https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases"><img src="https://img.shields.io/github/downloads/IteraThor/Autodarts-for-BTT-Pi-V1.2/total?style=for-the-badge&label=Downloads&labelColor=0b1428&color=2563eb" alt="Downloads"></a>
</p>

<p align="center">
  <a href="#1--herunterladen"><b>Einrichten</b></a> ·
  <a href="#teileliste"><b>Teile</b></a> ·
  <a href="AUTOGLOW.de.md"><b>LED-Licht</b></a> ·
  <a href="BTT-Touchscreen.de.md"><b>Touchscreen</b></a> ·
  <a href="#board-einstellungen"><b>Einstellungen</b></a> ·
  <a href="#hilfe"><b>Hilfe</b></a>
</p>

## Ein Board, ein Netzteil

Ursprünglich für 3D-Drucker entwickelt, heute ein richtig gutes Autodarts-Gerät:

- **12-V-Eingang:** ein einziges Netzteil für dein Licht und das Autodarts-Gehirn
- **WLED-Nutzer?** Kein ESP32 nötig: Die GPIO-Pins steuern deinen LED-Streifen direkt mit [AutoGlow Lite](AUTOGLOW.de.md), vorinstalliert auf dem Image. Nimm die 12-V-Version des WS281x, dann läuft er am selben Netzteil
- **Rund 50 €:** spar noch mehr, denn du brauchst kein zusätzliches Netzteil und keinen USB-Verteiler
- **Einschalten und spielen:** in unter 20 Sekunden bereit. Mit dem optionalen Touchscreen ist das Scoreboard schon nach etwa 6 Sekunden da

![Herunterladen, flashen, einstecken, WLAN am Handy, anmelden, spielen](assets/steps-de.svg)

## Teileliste

| Teil | Hinweise |
|---|---|
| **BTT Pi V1.2** | [AliExpress-Shop 1](https://s.click.aliexpress.com/e/_c3LlqelT) · [AliExpress-Shop 2](https://s.click.aliexpress.com/e/_c2JK1asZ) |
| **microSD-Karte** | 16 GB oder mehr |
| **Netzteil** | 12 V **oder** USB-C, siehe [welches Netzteil](#welches-netzteil) |
| **12-V-LED-Streifen WS281x** | Optional: [AutoGlow Lite](AUTOGLOW.de.md) |
| **7"-Touchscreen BTT HDMI7** | Optional: [Touchscreen-Scoreboard](BTT-Touchscreen.de.md) |

Außerdem brauchst du WLAN (2,4 GHz) oder ein Netzwerkkabel, ein Handy und einen Computer mit SD-Kartenleser.

### Welches Netzteil?

| Das willst du versorgen | Das brauchst du |
|---|---|
| Nur BTT Pi | USB-C 5 V, 3 A, **plus Jumper** (siehe unten) |
| BTT Pi + Licht | 12 V, **3 A** |
| BTT Pi + Licht + WLED-Streifen (12-V-WS281x) | 12 V, **mindestens 5 A** |

> [!IMPORTANT]
> **USB-C funktioniert nur mit einem Jumper auf `J8`**, den zwei Pins neben der USB-C-Buchse. Er liegt meist nicht bei, also gleich mitbestellen. **Du nutzt 12 V? Dann muss `J8` leer bleiben.** Siehe Seite 6 im [BTT-Handbuch](https://github.com/bigtreetech/BTT-Pi/blob/master/BIGTREETECH%20Pi%20V1.2%20User%20Manual.pdf) (Englisch).

![Stromversorgung A: ein 12-V-Netzteil für BTT Pi und LED-Streifen. B: USB-C 5 V 3 A mit Jumper auf J8](assets/power-de.svg)

---

## 1 · Herunterladen

- **Board-Image:** Öffne die [Releases](https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases) und klicke beim neuesten Release, das eine hat, unter *Assets* auf die `.img.xz`-Datei (etwa 600 MB). Ein älteres Image ist in Ordnung: Das Board aktualisiert seine Software selbst
- **Flash-Programm:** [balenaEtcher](https://etcher.balena.io/)

<img src="assets/screens/1-release.png" width="640" alt="Release-Seite, Assets: die .img.xz-Datei herunterladen">

## 2 · SD-Karte flashen

**balenaEtcher** → *Flash from file* (die `.img.xz`) → *Select target* (deine SD-Karte) → **Flash!**

<img src="assets/screens/2-etcher.png" width="560" alt="balenaEtcher: Flash from file, Select target, Flash!">

> [!TIP]
> Windows zeigt die SD-Karte danach nicht an? Nutze **Start → Ein/Aus → Neu starten** (nicht Herunterfahren).

## 3 · Einstecken

SD-Karte rein, Kameras rein, Stromkabel zuletzt. Es gibt keinen Einschalter: Das Board startet von selbst, sobald es Strom hat. Der erste Start dauert **etwa 3 Minuten** (das Board richtet sich einmalig ein).

<img src="assets/screens/3-plug-in-de.svg" width="640" alt="SD-Karte in den Schacht, Kameras in die USB-Buchsen, dann das Stromkabel">

*Du nutzt ein Netzwerkkabel? Überspringe Schritt 4 und öffne `http://autodarts.local` auf einem Handy oder PC im selben Netzwerk.*

## 4 · Mit deinem WLAN verbinden

> [!NOTE]
> Die Einrichtungsseite und die Board-Einstellungen im Browser gibt es bisher nur auf Englisch. Die Namen der Schaltflächen stehen hier deshalb so, wie du sie dort siehst.

| Mit `Autodarts-Setup` verbinden | Dein WLAN wählen | Eine halbe Minute warten |
|:---:|:---:|:---:|
| <img src="assets/screens/4-join-setup-wifi-de.svg" width="230" alt="WLAN-Liste am Handy mit Autodarts-Setup"> | <img src="assets/screens/4-pick-wifi.png" width="230" alt="Einrichtungsseite: WLAN antippen, Passwort eingeben, Connect antippen"> | <img src="assets/screens/4-joining.png" width="230" alt="Das Board verbindet sich mit deinem WLAN"> |

1. Verbinde dein Handy mit dem WLAN **`Autodarts-Setup`** (kein Passwort).
2. Eine Seite öffnet sich von selbst (wie beim Hotel-WLAN). Falls nicht, öffne `http://10.42.0.1`.
3. Tippe auf dein WLAN, gib das Passwort ein und tippe auf **Connect** (Verbinden).

Dein Handy wechselt zurück in dein WLAN, und auf **`http://autodarts.local`** geht es weiter.

## 5 · Anmelden

| Neues oder vorhandenes Board |
|:---:|
| <img src="assets/screens/5-choose-board.png" width="230" alt="Als neues Board einrichten oder eines deiner Boards hierher umziehen"> |

Tippe auf **Sign in with Autodarts** (Mit Autodarts anmelden): Der Code ist schon eingetragen. Komm danach auf die Seite zurück.
Ein neues Konto bekommt von selbst ein neues Board. Hat dein Konto schon Boards, wählst du: ein neues einrichten oder ein vorhandenes auf dieses Board umziehen.

Das Board prüft auch, welche Kameras angeschlossen sind, und wählt eine Auflösung, bei der **jede** Kamera ein Bild liefert.

## 6 · Kalibrieren und spielen

<img src="assets/screens/6-ready.png" width="230" alt="Bereit zum Spielen">

Kalibriere einmal am Computer unter **`http://autodarts.local:3180`** und tippe dann auf **Play** (Spielen).
Ab jetzt gilt: Strom einstecken, und Autodarts startet von selbst. Es aktualisiert sich auch selbst, nach dem Start und nachts (in den Einstellungen abschaltbar).
Die Board-Software (Touchscreen-Scoreboard und Einstellungsseite) aktualisierst du mit einem Tipp: Das Board sucht einmal am Tag und zeigt **Update bereit** auf dem Touchscreen (*Einstellungen*) sowie **Update ready** auf der Einstellungsseite (*Board software*). Startet eine neue Version nicht, kehrt das Board von selbst zur vorherigen zurück.

> [!NOTE]
> Du nimmst das Board mit? Es merkt sich jedes WLAN, mit dem es verbunden war. An einem neuen Ort öffnet es nach einer Minute wieder `Autodarts-Setup`. Wiederhole dann einfach Schritt 4.

---

## Optional: Touchscreen dazu

<p align="center"><a href="BTT-Touchscreen.de.md"><img src="assets/touchscreen/tour-de.webp" width="820" alt="Animierter Rundgang am Touchscreen: Regeln, Spieler, Bots, ein Match mit Checkout, Dart korrigieren, Game Shot, Einstellungen, WLAN, Energie, Updates und Designs"></a></p>

Schließ einen **7"-Touchscreen BTT HDMI7** an, und das Board macht daraus von selbst ein Scoreboard, auf Wunsch auf Deutsch. Er ist optional: Ohne Bildschirm funktioniert alles andere genauso. **[Zum Rundgang →](BTT-Touchscreen.de.md)**

## Board-Einstellungen

Alles Weitere findest du auf **`http://autodarts.local/settings`** (oder über *Board settings* auf der Einrichtungsseite). Bildschirm, Tastatur oder Terminal brauchst du nicht.

<img src="assets/screens/settings.png" width="720" alt="Board-Einstellungen: Autodarts-Version, Updates, Kameras">

| Bereich | Was du tun kannst |
|---|---|
| **Autodarts** | Jetzt aktualisieren · automatische Updates an/aus · beliebige Stable- oder Beta-Version installieren · neu starten · Kamerastatus, Auflösung und automatische Kameraprüfung |
| **LED lighting** (LED-Licht) | An/aus, LED-Einstellungen, Verknüpfung mit deinem Autodarts-Konto ([AutoGlow-Lite-Anleitung](AUTOGLOW.de.md)) |
| **Time** (Uhrzeit) | Uhr und Zeitzone des Boards mit dem Handy abgleichen |
| **Network** (Netzwerk) | Gespeicherte WLANs · mit einem anderen WLAN verbinden |
| **System** | Temperatur, Arbeitsspeicher, Speicherplatz · System aktualisieren · neu starten · ausschalten |
| **Board software** (Board-Software) | Version des Touchscreen-Scoreboards und dieser Seite · nach Updates suchen · mit einem Tipp installieren |
| **Remote access** (Fernzugriff) | Optional [Tailscale](https://tailscale.com), um das Board von überall zu erreichen · SSH an/aus |
| **Logs** (Protokolle) | Protokolle für den Support ansehen oder herunterladen |

## Hilfe

<details>
<summary><b>Problemlösung</b></summary>

| Problem | Lösung |
|---|---|
| `Autodarts-Setup` erscheint nicht | Nach dem ersten Einstecken 3 Minuten warten · es öffnet sich nur, wenn das Board eine Minute lang kein Netzwerk hat |
| `autodarts.local` lässt sich nicht öffnen | Handy und Board müssen im selben WLAN sein · versuche die Adresse des Boards aus deinem Router (Gerät **autodarts**) · manche Android-Handys brauchen die Adresse statt des Namens |
| Falsches WLAN-Passwort | Das Board öffnet nach einer Minute wieder `Autodarts-Setup`. Wiederhole Schritt 4 |
| Eine Kamera zeigt kein Bild | Settings → Autodarts → Cameras → **Find working settings automatically** · andere USB-Buchsen versuchen |
| Die Uhr des Boards geht falsch | Settings → Time → **Sync time** |
</details>

<details>
<summary><b>Für Bastler: SSH und selbst bauen</b></summary>

**SSH** ist ab Werk aus. Schalte es unter Settings → Remote access ein (das Passwort wählst du), oder lege vor dem Start eine leere Datei namens `ssh` auf das Laufwerk **BOOT** der SD-Karte. Benutzer: `autodarts`, Standardpasswort `autodarts`. Bitte ändere es.

**Eigenes Board ohne das Image bauen:** Flashe das Image `CB1_Debian13_minimal` von [BTTs Release-Seite](https://github.com/bigtreetech/CB1/releases), und lege beim ersten Anmelden einen Benutzer an. Oder nimm einen **Raspberry Pi 4 oder 5**: Flashe *Raspberry Pi OS Lite (64-bit)* mit dem Raspberry Pi Imager (Benutzer, WLAN und SSH dort einstellen). Dann ausführen:

```
curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash
```

Das installiert Autodarts, das Einrichtungs-WLAN, die Einstellungsseite `autodarts.local` und den Updater. So gebaut (BTT oder Raspberry Pi) läuft das Board ohne Bildschirm: Touchscreen, Schnellstart und AutoGlow Lite gibt es nur mit dem BTT-Image.

| Ordner | Was es ist |
|---|---|
| [`scoreboard-rs/`](scoreboard-rs) | Touchscreen-Scoreboard für den 7"-Bildschirm BTT HDMI7 (Rust): Dieses läuft auf dem Board |
| [`scoreboard/`](scoreboard) | Dasselbe Scoreboard in Python (Reserve), seine Schriften und die Teile für den schnellen Start |
| [`wifi-portal/`](wifi-portal) | Einrichtungs-WLAN, Anmeldeseite `autodarts.local` und die Einstellungsseite |
| [`updater/`](updater) | Updates der Board-Software aus den Releases dieses Repositorys ([so veröffentlicht man eines](updater/RELEASING.md), auf Englisch) |
| [`auto-update/`](auto-update) | Autodarts-Update nach dem Start und jede Nacht (im Image an, Schalter in den Einstellungen) |
| [`sd-image/`](sd-image) | Baut aus einem laufenden Board das fertige Image, ohne persönliche Daten |
| [`setup-autodarts.sh`](setup-autodarts.sh) | Macht aus einem frischen CB1-Image oder Raspberry Pi OS Lite ein schlankes Autodarts-Board |
</details>

<sub>Community-Projekt, kein offizielles Produkt von BIGTREETECH oder Autodarts. Board-Handbuch, Pinbelegung und 3D-Modelle: [bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi)</sub>
