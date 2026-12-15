# Touchscreen scoreboard

Add a **7" BTT HDMI7 touchscreen** to your board and it becomes a scoreboard right next to the dartboard. Big scores, checkout hints, start matches and fix darts with one finger. No phone, tablet or PC needed while you play.

<img src="assets/touchscreen/match.png" width="640" alt="Match screen: the thrower's score big, checkout T20 T19 D12, the darts of this turn">

## Why you want it

| | |
|---|---|
| **Readable from the oche** | Huge numbers, one row per player, the thrower's row on top |
| **Ready in seconds** | The picture is on the screen about 6 seconds after you plug in the power |
| **No extra device** | Start, play and finish a match on the screen. Your phone stays in your pocket |
| **Fix wrong darts** | Tap a dart, turn the wheel, tap the right field. Done |
| **Light on the board** | A small program drawn straight to the screen, no web browser. Autodarts keeps the board's power |
| **Same SD card image** | Screen plugged in: scoreboard. No screen: the board runs as before |
| **Updates with one tap** | New versions show up in *Settings* on the screen |

## What you need

| Part | Notes |
|---|---|
| **BTT HDMI7** | 7" touchscreen, 1024 × 600 |
| **HDMI cable** | For the picture |
| **USB cable** | For touch |

Plug the screen in **before** you plug in the board's power: the board checks for a screen when it starts. Everything is already on the [board image](README.md#1--download), nothing to install.

---

## A tour

### 1 · Start

<img src="assets/touchscreen/boot.png" width="480" alt="Start-up picture: BTT × Autodarts by IteraThor, with a loading bar">

Plug in the power. The start-up picture shows up at once, the scoreboard a few seconds later.

### 2 · Home screen

<img src="assets/touchscreen/start.png" width="480" alt="Home screen: New match card with Start, clock, your Autodarts account, Settings">

Your last players and rules are remembered. Tap **Start** to check the players, or the gear for the rules.
*Other games:* start them on your phone and the screen follows along.

### 3 · Sign in

<img src="assets/touchscreen/sign-in.png" width="480" alt="Sign in: scan the QR code with your phone, or type username and password">

Only needed once. Scan the code with your phone, or type your Autodarts login on the screen. The password is not stored.

### 4 · Set up a match

| Players | Bots | Rules |
|:---:|:---:|:---:|
| <img src="assets/touchscreen/players.png" width="260" alt="Players: you, guests, bots, recent names"> | <img src="assets/touchscreen/bot.png" width="260" alt="Bot: level, speed, throws first"> | <img src="assets/touchscreen/rules.png" width="260" alt="Match settings: score, legs, in, out, bull-off"> |
| You, guests by name, recent names | Level and speed | 121 to 901, in, out, legs, sets, bull-off |

### 5 · Play

| Two players | Four players |
|:---:|:---:|
| <img src="assets/touchscreen/match.png" width="400" alt="Two players, checkout suggestion"> | <img src="assets/touchscreen/match-4-players.png" width="400" alt="Four players: the thrower big, the others small"> |

The thrower's row is big, with a **checkout suggestion** in yellow as soon as a finish is possible.

| Bust | Remove darts |
|:---:|:---:|
| <img src="assets/touchscreen/bust.png" width="400" alt="Bust: the row turns red"> | <img src="assets/touchscreen/remove-darts.png" width="400" alt="Remove darts: the row turns orange"> |

You see at a glance what happened, even from a few metres away.

### 6 · Fix a dart

<img src="assets/touchscreen/fix-dart.png" width="480" alt="Fix a dart: number wheel on the left, Single, Double, Triple, 25, Bull, Miss on the right">

Camera got it wrong? Tap the dart. Turn the wheel to the right number (neighbours on the board are next to each other), then tap **Single**, **Double** or **Triple**. The camera's reading is marked in yellow.

### 7 · Match controls

<img src="assets/touchscreen/controls.png" width="480" alt="Bottom row: Undo, Next player, Reset board, Calibrate, End match">

Tap anywhere during a match: **Undo**, **Next player**, **Reset board**, **Calibrate**, **End match**. The row hides again by itself.

### 8 · Game shot

<img src="assets/touchscreen/winner.png" width="480" alt="Game shot and the match: IteraThor">

---

## Settings on the screen

<img src="assets/touchscreen/settings.png" width="480" alt="Settings: Autodarts account, Wi-Fi, time, language, restart and shut down, update, look">

| | |
|---|---|
| **Autodarts account** | Sign out, switch to another of your boards |
| **Wi-Fi** | Pick a network and type its password on the screen |
| **Time** | See if the clock is right, sync it with one tap |
| **Restart / Shut down** | Switch the board off safely |
| **Look** | Three colour styles, see below |
| **Update** | Shows **Update ready** when there is a new version |

| Wi-Fi | Board software update |
|:---:|:---:|
| <img src="assets/touchscreen/wifi.png" width="400" alt="Wi-Fi networks list"> | <img src="assets/touchscreen/update.png" width="400" alt="Board software: installed version, a new version is ready, Update button"> |

Updates never install by themselves: you tap **Update**. If a new version does not start, the board goes back to the previous one by itself.

### Three looks

| Night | Graphite | Blue |
|:---:|:---:|:---:|
| <img src="assets/touchscreen/start.png" width="260" alt="Night look"> | <img src="assets/touchscreen/look-graphite.png" width="260" alt="Graphite look"> | <img src="assets/touchscreen/look-blue.png" width="260" alt="Blue look"> |

Tap **Look** in the settings to switch. The match screen stays the same in all three, made for good contrast on this screen.

---

<sub>[Back to the setup guide](README.md) · The scoreboard's code is in [`scoreboard/`](scoreboard). Screenshots show example players.</sub>
