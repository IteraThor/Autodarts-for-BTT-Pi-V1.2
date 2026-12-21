<p align="center"><b>English</b> · <a href="AUTOGLOW.de.md">Deutsch</a></p>

# AutoGlow Lite

AutoGlow Lite comes preinstalled with the [board image](README.md#1--download) and drives a 12 V WS281x LED strip straight from the GPIO pins. Put the strip wherever you like.
It lights up in the colour of the player whose turn it is, flashes your hits, and celebrates won legs and matches. It is switched off until you turn it on.

## What you need

| Part | Notes |
|---|---|
| **12 V WS281x LED strip** | Three wires: **12 V**, **DATA** (also called DIN or DI) and **GND**. Tested with 45 LEDs |
| **12 V power supply, 5 A or more** | The same one that powers the board, see [which power supply](README.md#which-power-supply) |

## 1 · Wire it

> [!WARNING]
> Unplug the power first. Never put 12 V on a pin of the 40-pin header: it breaks the board.

**Find pin 19.** On the long pin header, pin 1 has the **square** pad (the end next to *POWER IN*). Pin 19 is in the same row as pin 1, the **10th pin** counted from there.

<img src="assets/autoglow/pins.svg" width="820" alt="40-pin header from above: pin 1 is the square pad at the POWER IN end, pin 19 is the 10th pin in the same row and carries DATA">

**Connect the three wires:**

| Strip wire | Goes to |
|---|---|
| **DATA** (DIN) | Pin 19 on the header |
| **12 V** | **12 V** screw of the board's *POWER IN* terminal |
| **GND** | **GND** screw of the board's *POWER IN* terminal |

The strip's power wires go into the same screws as the power supply's wires: two wires in each screw.

<img src="assets/autoglow/wiring.svg" width="820" alt="Wiring: the strip's 12 V and GND wires go into the board's POWER IN screws next to the supply's wires; the strip's DATA wire goes to pin 19">

- Use the **input end** of the strip: the little arrows printed on the strip point away from it.
- No level shifter is needed: the board's 3.3 V signal drives the strip directly.

> [!TIP]
> Keep the **DATA wire short**. Run the strip's GND wire right next to it, or twist the two together. A long, loose data wire acts like an antenna and can garble the signal: flickering or random colours.

## 2 · Turn it on

Open **`http://autodarts.local/settings`** → **LED lighting** and switch **LED lighting** on. The strip shows its *Waiting* look.

## 3 · Link it to Autodarts

AutoGlow follows your matches live, so it needs your Autodarts account once.

In **LED lighting**, tap **Link to Autodarts account**. Open the link that appears, sign in and confirm. The page carries on by itself and *Linked to Autodarts* changes to **Yes**.

## 4 · Pick a look

Tap **LED settings** (or open `http://autodarts.local:8080`). This opens the AutoGlow page. Under **Presets**, choose one of five looks:

| Look | What it does |
|---|---|
| **Minimal** | Only shows whose turn it is. Calm and camera-friendly |
| **Classic** | Clear player colours, gentle changes and a few highlights (the default) |
| **Arena** | Bold, like a stage match, with a hit locator around the board |
| **Show** | Big moments feel big: score tiers, sparkle and rainbow finales |
| **Party** | Everything celebrates. Flashing during turns may disturb dart detection |

That's it: start a match in Autodarts and the strip follows along.

---

## Make it your own

The AutoGlow page shows a chart of a match. **Click any part of it to change it**, then tap **Save**.

### Match steps

| Step | When it plays |
|---|---|
| **Waiting** | Between games |
| **Bull-off** | While players throw for the bull to decide who starts |
| **Game starts** | A short intro when the match begins |
| **Player's turn** | The base look of every match, in that player's colour |
| **Pulling darts** | While darts are pulled from the board |
| **Leg won** | In the winner's colour. The next leg waits for it |
| **Match won** | The finale. Afterwards the lights go back to *Waiting* |

### Hits

A short effect for each dart: **Single**, **Double**, **Triple**, **Bull**, **Miss**, **Bust**, **Ton** (100+), **Ton-40** (140+) and **180**. A Ton, Ton-40 or 180 plays instead of the effect for its last dart.

For every step and hit you can set the effect, colours, brightness, speed and how long it lasts. **Test on my lights** shows it on the strip right away.

### Player colours

Up to 6 players, each with their own colour. The defaults are blue, orange, magenta, teal, yellow and white: easy to tell apart, also with colour blindness. Change them under **Players**.

### Camera-friendly

Autodarts finds darts in the camera pictures, and strong flashes can confuse it. With **Camera-friendly** on (the default), hits during a turn play at half strength and for at most a second. Leg and match celebrations stay full.

### Hit locator

For a strip around the dartboard: lights the part of the strip next to the number that was hit, in the player's colour. Turn it on under **Profile settings → Hit locator**, then check it once:

1. Tap **Show 20**. The top of the board should light up. If not, enter the number of the LED that sits at the 20 in **LED at the 20** (the first LED is 1).
2. Tap **Show 6**. The right side should light up. If the left side does, switch to **Anticlockwise**.

### When nobody plays

| Setting | Default |
|---|---|
| **Lights between games** | On, with an effect you choose |
| **Dim after** | 10 minutes without darts, to 60 % |
| **Switch off after** | 30 minutes without darts |

The next dart, a pulled dart or a new match turns the lights back on.

---

## Help

<details>
<summary><b>Troubleshooting</b></summary>

| Problem | Fix |
|---|---|
| Strip stays dark | Settings → LED lighting is on? · DATA on **pin 19** (10th pin from the square pad, same row)? · wired to the **input end** of the strip (arrows point away)? |
| Flickering or random colours | Shorten the DATA wire and run the GND wire right along it, or twist them together |
| Lights don't follow the match | Settings → LED lighting → *Linked to Autodarts* must say **Yes**. If not, tap **Link to Autodarts account** |
| Wrong colours (red shows as green) | The strip uses a different colour order, see *For tinkerers* below |
| Only part of the strip lights up | Your strip has more than 45 LEDs, see *For tinkerers* below |
| Darts are missed while the lights flash | Turn **Camera-friendly** on, or pick **Minimal** or **Classic** |
| Something else | Settings → Logs → **LED lighting** |
</details>

<details>
<summary><b>For tinkerers</b></summary>

AutoGlow Lite runs as the user service `autoglow2` (`systemctl --user status autoglow2`) and uses about a fifth of one CPU core at 40 frames per second. Strip settings are in `~/autoglow2/config.json`. Restart the service after changing them:

| Key | Default | Meaning |
|---|---|---|
| `led_count` | `45` | Number of LEDs on the strip |
| `color_order` | `"RGB"` | Colour order, e.g. `"GRB"` for most WS2812 strips |
| `global_brightness` | `255` | Maximum brightness, 0 to 255 |
| `fps` | `40` | Frames per second |
| `spi_device` | `[1, 0]` | `/dev/spidev1.0`, its MOSI line is pin 19 |
| `web_port` | `8080` | Port of the AutoGlow page |

Looks and match steps are saved in `~/autoglow2/game_flows.json`.
</details>

<sub>Pin numbers and board drawing: [BTT Pi V1.2 manual](https://github.com/bigtreetech/BTT-Pi/blob/master/BIGTREETECH%20Pi%20V1.2%20User%20Manual.pdf), page 7.</sub>
