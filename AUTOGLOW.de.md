<p align="center"><a href="AUTOGLOW.md">English</a> · <b>Deutsch</b></p>

# AutoGlow Lite

AutoGlow Lite ist auf dem [Board-Image](README.de.md#1--herunterladen) schon vorinstalliert und steuert einen 12-V-WS281x-LED-Streifen direkt über die GPIO-Pins. Den Streifen bringst du an, wo du willst.
Er leuchtet in der Farbe des Spielers, der dran ist, lässt deine Treffer aufblitzen und feiert gewonnene Legs und Matches. Er bleibt aus, bis du ihn einschaltest.

## Was du brauchst

| Teil | Hinweise |
|---|---|
| **12-V-LED-Streifen WS281x** | Drei Drähte: **12 V**, **DATA** (auch DIN oder DI) und **GND**. Getestet mit 45 LEDs |
| **12-V-Netzteil, mindestens 5 A** | Dasselbe, das das Board versorgt, siehe [welches Netzteil](README.de.md#welches-netzteil) |

## 1 · Anschließen

> [!WARNING]
> Zuerst den Strom abziehen. Nie 12 V auf einen Pin der 40-Pin-Leiste geben: Das zerstört das Board.

**Pin 19 finden.** Auf der langen Pin-Leiste hat Pin 1 das **eckige** Lötauge (das Ende neben *POWER IN*). Pin 19 liegt in derselben Reihe wie Pin 1, als **10. Pin** von dort gezählt.

<img src="assets/autoglow/pins-de.svg" width="820" alt="40-Pin-Leiste von oben: Pin 1 ist das eckige Lötauge am Ende bei POWER IN, Pin 19 ist der 10. Pin in derselben Reihe und führt DATA">

**Die drei Drähte anschließen:**

| Draht am Streifen | Geht an |
|---|---|
| **DATA** (DIN) | Pin 19 der Pin-Leiste |
| **12 V** | Schraube **12 V** der Klemme *POWER IN* am Board |
| **GND** | Schraube **GND** der Klemme *POWER IN* am Board |

Die Stromdrähte des Streifens kommen in dieselben Schrauben wie die Drähte des Netzteils: zwei Drähte pro Schraube.

<img src="assets/autoglow/wiring-de.svg" width="820" alt="Verkabelung: 12 V und GND des Streifens gehen neben den Drähten des Netzteils in die Schrauben von POWER IN, der DATA-Draht des Streifens geht an Pin 19">

- Nimm das **Eingangsende** des Streifens: Die kleinen aufgedruckten Pfeile zeigen davon weg.
- Kein Pegelwandler nötig: Das 3,3-V-Signal des Boards steuert den Streifen direkt.

> [!TIP]
> Halte den **DATA-Draht kurz**. Führe den GND-Draht des Streifens direkt daneben oder verdrille beide miteinander. Ein langer, loser Datendraht wirkt wie eine Antenne und kann das Signal stören: Flackern oder falsche Farben.

## 2 · Einschalten

Öffne **`http://autodarts.local/settings`** → **LED lighting** und schalte **LED lighting** ein. Der Streifen zeigt seinen *Waiting*-Look.

## 3 · Mit Autodarts verbinden

AutoGlow folgt deinen Matches live und braucht dafür einmal dein Autodarts-Konto.

Tippe unter **LED lighting** auf **Link to Autodarts account**. Öffne den Link, der erscheint, melde dich an und bestätige. Die Seite macht von selbst weiter, und *Linked to Autodarts* wechselt auf **Yes**.

## 4 · Look wählen

Tippe auf **LED settings** (oder öffne `http://autodarts.local:8080`). Das öffnet die AutoGlow-Seite. Unter **Presets** wählst du einen von fünf Looks:

| Look | Was er macht |
|---|---|
| **Minimal** | Zeigt nur, wer dran ist. Ruhig und kamerafreundlich |
| **Classic** | Klare Spielerfarben, sanfte Wechsel und ein paar Highlights (Standard) |
| **Arena** | Kräftig wie bei einem Bühnenmatch, mit Treffer-Anzeige rund ums Board |
| **Show** | Große Momente wirken groß: Punkte-Stufen, Funkeln und Regenbogen-Finale |
| **Party** | Alles wird gefeiert. Blinken während des Zugs kann die Darterkennung stören |

Fertig: Starte ein Match in Autodarts, und der Streifen spielt mit.

---

## Nach deinem Geschmack

Die AutoGlow-Seite zeigt den Ablauf eines Matches als Diagramm. **Klicke auf einen beliebigen Teil, um ihn zu ändern**, dann auf **Save**.

### Match-Schritte

| Schritt | Wann er läuft |
|---|---|
| **Waiting** | Zwischen den Spielen |
| **Bull-off** | Während auf das Bull geworfen wird, um den Anwurf auszuspielen |
| **Game starts** | Ein kurzes Intro zum Matchbeginn |
| **Player's turn** | Der Grund-Look jedes Matches, in der Farbe des Spielers |
| **Pulling darts** | Während die Darts aus der Scheibe gezogen werden |
| **Leg won** | In der Farbe des Siegers. Das nächste Leg wartet darauf |
| **Match won** | Das Finale. Danach geht das Licht zurück auf *Waiting* |

### Treffer

Ein kurzer Effekt für jeden Dart: **Single**, **Double**, **Triple**, **Bull**, **Miss**, **Bust**, **Ton** (100+), **Ton-40** (140+) und **180**. Ton, Ton-40 und 180 laufen statt des Effekts für ihren letzten Dart.

Für jeden Schritt und Treffer stellst du Effekt, Farben, Helligkeit, Tempo und Dauer ein. **Test on my lights** zeigt ihn sofort am Streifen.

### Spielerfarben

Bis zu 6 Spieler, jeder mit eigener Farbe. Standard sind Blau, Orange, Magenta, Türkis, Gelb und Weiß: gut zu unterscheiden, auch bei Farbenblindheit. Ändern kannst du sie unter **Players**.

### Kamerafreundlich

Autodarts erkennt Darts in den Kamerabildern, und starkes Blinken kann das stören. Mit **Camera-friendly** an (Standard) laufen Treffer während des Zugs mit halber Stärke und höchstens eine Sekunde. Leg- und Match-Feiern bleiben voll.

### Treffer-Anzeige

Für einen Streifen rund um die Dartscheibe: lässt den Teil des Streifens neben der getroffenen Zahl in der Spielerfarbe leuchten. Schalte sie unter **Profile settings → Hit locator** ein und prüfe sie einmal:

1. Tippe auf **Show 20**. Oben am Board sollte es leuchten. Wenn nicht, trag bei **LED at the 20** die Nummer der LED ein, die bei der 20 sitzt (die erste LED ist 1).
2. Tippe auf **Show 6**. Rechts sollte es leuchten. Leuchtet es links, stell auf **Anticlockwise**.

### Wenn keiner spielt

| Einstellung | Standard |
|---|---|
| **Lights between games** | An, mit einem Effekt deiner Wahl |
| **Dim after** | Nach 10 Minuten ohne Dart, auf 60 % |
| **Switch off after** | Nach 30 Minuten ohne Dart |

Der nächste Dart, ein gezogener Dart oder ein neues Match schaltet das Licht wieder ein.

---

## Hilfe

<details>
<summary><b>Fehlersuche</b></summary>

| Problem | Lösung |
|---|---|
| Streifen bleibt dunkel | Einstellungen → LED lighting an? · DATA auf **Pin 19** (10. Pin ab dem eckigen Lötauge, gleiche Reihe)? · am **Eingangsende** des Streifens angeschlossen (Pfeile zeigen weg)? |
| Flackern oder falsche Farben | DATA-Draht kürzen und den GND-Draht direkt daneben führen oder beide verdrillen |
| Licht folgt dem Match nicht | Einstellungen → LED lighting → *Linked to Autodarts* muss **Yes** zeigen. Wenn nicht, tippe auf **Link to Autodarts account** |
| Falsche Farben (Rot wird Grün) | Der Streifen hat eine andere Farbreihenfolge, siehe *Für Bastler* unten |
| Nur ein Teil des Streifens leuchtet | Dein Streifen hat mehr als 45 LEDs, siehe *Für Bastler* unten |
| Darts werden beim Blinken übersehen | **Camera-friendly** einschalten, oder **Minimal** bzw. **Classic** wählen |
| Etwas anderes | Einstellungen → Logs → **LED lighting** |
</details>

<details>
<summary><b>Für Bastler</b></summary>

AutoGlow Lite läuft als Benutzerdienst `autoglow2` (`systemctl --user status autoglow2`) und braucht bei 40 Bildern pro Sekunde etwa ein Fünftel eines CPU-Kerns. Die Streifen-Einstellungen stehen in `~/autoglow2/config.json`. Starte den Dienst nach einer Änderung neu:

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `led_count` | `45` | Anzahl der LEDs am Streifen |
| `color_order` | `"RGB"` | Farbreihenfolge, z. B. `"GRB"` für die meisten WS2812-Streifen |
| `global_brightness` | `255` | Maximale Helligkeit, 0 bis 255 |
| `fps` | `40` | Bilder pro Sekunde |
| `spi_device` | `[1, 0]` | `/dev/spidev1.0`, dessen MOSI-Leitung ist Pin 19 |
| `web_port` | `8080` | Port der AutoGlow-Seite |

Looks und Match-Schritte stehen in `~/autoglow2/game_flows.json`.
</details>

<sub>Pin-Nummern und Board-Zeichnung: [Handbuch BTT Pi V1.2](https://github.com/bigtreetech/BTT-Pi/blob/master/BIGTREETECH%20Pi%20V1.2%20User%20Manual.pdf), Seite 7.</sub>
