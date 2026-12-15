# Autodarts on the BTT Pi V1.2

Run your [Autodarts](https://autodarts.io) board on a **BIGTREETECH Pi V1.2**. Flash one file, set it up from your phone, play. No computer skills needed.

![Download, flash, plug in, Wi-Fi from your phone, sign in, play](assets/steps.svg)

> [!TIP]
> **Got a 7" BTT touchscreen?** The board turns it into a scoreboard by itself: big scores, start matches, fix darts with one finger. [See what it does](BTT-Touchscreen.md)

<img src="assets/touchscreen/match.png" width="480" alt="Touchscreen scoreboard during a match">

## Parts list

| Part | Notes |
|---|---|
| **BTT Pi V1.2** | [AliExpress shop 1](https://s.click.aliexpress.com/e/_c3LlqelT) · [AliExpress shop 2](https://s.click.aliexpress.com/e/_c2JK1asZ) (affiliate links: they support this project at no extra cost to you) |
| **microSD card** | 16 GB or more |
| **Power supply** | 12 V **or** USB-C 5 V 3 A, see below |
| **7" BTT HDMI7 touchscreen** | Optional: [touchscreen scoreboard](BTT-Touchscreen.md) |
| Cameras, mounting, LED strip | *to be added* |

You also need Wi-Fi (2.4 GHz) or a network cable, a phone, and a computer with an SD card reader.

![Power option A: one 12 V supply for the BTT Pi and LED strip. Option B: USB-C 5 V 3 A](assets/power.svg)

---

## 1 · Download

- **Board image:** open the [releases](https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases) and click the `.img.xz` file under *Assets* of the newest release that has one (about 600 MB). An older image is fine: the board updates its software itself
- **Flash tool:** [balenaEtcher](https://etcher.balena.io/)

<img src="assets/screens/1-release.png" width="640" alt="Release page, Assets: download the .img.xz file">

## 2 · Flash the SD card

**balenaEtcher** → *Flash from file* (the `.img.xz`) → *Select target* (your SD card) → **Flash!**

<img src="assets/screens/2-etcher.png" width="560" alt="balenaEtcher: Flash from file, Select target, Flash!">

> [!TIP]
> SD card not showing on Windows afterwards? Use **Start → Power → Restart** (not Shut down).

## 3 · Plug in

SD card in, cameras in, power cable last. There is no power button: the board starts by itself as soon as it has power. The first start takes **about 3 minutes** (the board sets itself up once).

<img src="assets/screens/3-plug-in.svg" width="640" alt="SD card into the slot, cameras into the USB ports, then the power cable">

*Using a network cable? Skip step 4 and open `http://autodarts.local` on a phone or PC in the same network.*

## 4 · Connect to your Wi-Fi

| Join `Autodarts-Setup` | Pick your Wi-Fi | Wait half a minute |
|:---:|:---:|:---:|
| <img src="assets/screens/4-join-setup-wifi.svg" width="230" alt="Phone Wi-Fi list with Autodarts-Setup"> | <img src="assets/screens/4-pick-wifi.png" width="230" alt="Setup page: tap your Wi-Fi, type its password, tap Connect"> | <img src="assets/screens/4-joining.png" width="230" alt="Your board is joining your Wi-Fi"> |

1. On your phone, join the Wi-Fi **`Autodarts-Setup`** (no password).
2. A page opens by itself (like hotel Wi-Fi). If not, open `http://10.42.0.1`.
3. Tap your home Wi-Fi, type its password, tap **Connect**.

Your phone goes back to your home Wi-Fi and the page carries on at **`http://autodarts.local`**.

## 5 · Sign in

| Sign in | New or existing board |
|:---:|:---:|
| <img src="assets/screens/5-sign-in.png" width="230" alt="Sign in to Autodarts"> | <img src="assets/screens/5-choose-board.png" width="230" alt="Set up as a new board, or move one of your boards here"> |

Tap **Sign in with Autodarts**: the code is filled in for you. Come back to the page afterwards.
A new account gets a new board by itself. If your account already has boards, choose: set up a new one, or move an existing one to this board.

The board also checks which cameras are plugged in and picks a resolution that gives a picture on **every** camera.

## 6 · Calibrate and play

<img src="assets/screens/6-ready.png" width="230" alt="Ready to play">

Calibrate once on a computer at **`http://autodarts.local:3180`**, then tap **Play**.
From now on: plug in the power, and Autodarts starts by itself. It also updates itself after start-up and at night (you can turn this off in the settings).
The board software (touchscreen scoreboard and settings page) updates with one tap: the board checks once a day and shows **Update ready** on the touchscreen (*Settings*) and on the settings page (*Board software*). If a new version does not start, the board goes back to the previous one by itself.

> [!NOTE]
> Taking the board somewhere else? It remembers every Wi-Fi it has joined. In a new place it opens `Autodarts-Setup` again after a minute. Just repeat step 4.

---

## Board settings

Everything else is on **`http://autodarts.local/settings`** (or tap *Board settings* on the setup page). No screen, keyboard or terminal needed.

<img src="assets/screens/settings.png" width="720" alt="Board settings: Autodarts version, updates, cameras">

| Section | What you can do |
|---|---|
| **Autodarts** | Update now · automatic updates on/off · install any stable or beta version · restart · camera status, resolution and automatic camera check |
| **LED lighting** | On/off, LED settings, link to your Autodarts account |
| **Time** | Sync the board's clock and time zone with your phone |
| **Network** | Saved Wi-Fi networks · connect to a different Wi-Fi |
| **System** | Temperature, memory, storage · update the system · restart · shut down |
| **Board software** | Version of the touchscreen scoreboard and this page · check for updates · install with one tap |
| **Remote access** | Optional [Tailscale](https://tailscale.com) to reach the board from anywhere · SSH on/off |
| **Logs** | View or download logs for support |

<details>
<summary><b>Troubleshooting</b></summary>

| Problem | Fix |
|---|---|
| `Autodarts-Setup` doesn't show up | Wait 3 minutes after plugging in the first time · it only opens when the board has no network for a minute |
| `autodarts.local` won't open | Phone and board must be in the same Wi-Fi · try the board's address from your router (device **autodarts**) · some Android phones need the address instead of the name |
| Wrong Wi-Fi password | The board opens `Autodarts-Setup` again after a minute. Repeat step 4 |
| A camera shows no picture | Settings → Autodarts → Cameras → **Find working settings automatically** · try other USB ports |
| Board clock is wrong | Settings → Time → **Sync time** |
</details>

<details>
<summary><b>For tinkerers: SSH and building it yourself</b></summary>

**SSH** is off by default. Turn it on under Settings → Remote access (you choose the password), or put an empty file named `ssh` on the SD card's **BOOT** drive before starting the board. User: `autodarts`, default password `autodarts`. Please change it.

**Building your own board without the image:** flash BTT's `CB1_Debian13_minimal` image from [BTT's release page](https://github.com/bigtreetech/CB1/releases), create a user on first login, then:

```
curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash
git clone https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2.git && sudo bash Autodarts-for-BTT-Pi-V1.2/wifi-portal/install.sh
```

| Folder | What it is |
|---|---|
| [`scoreboard-rs/`](scoreboard-rs) | Touchscreen scoreboard for the 7" BTT HDMI7 screen (Rust): the one the board runs |
| [`scoreboard/`](scoreboard) | The same scoreboard in Python (fallback), its fonts, and the fast-start boot pieces |
| [`wifi-portal/`](wifi-portal) | Setup Wi-Fi, `autodarts.local` sign-in page and the settings page |
| [`updater/`](updater) | Board software updates from this repository's releases ([how to publish one](updater/RELEASING.md)) |
| [`auto-update/`](auto-update) | Autodarts update after start-up and every night (on in the image, switch in the settings) |
| [`sd-image/`](sd-image) | Builds the ready-to-flash image from a working board, with all personal data removed |
| [`setup-autodarts.sh`](setup-autodarts.sh) | Turns a fresh CB1 image into a lean Autodarts board |
</details>

<sub>Community project, not an official BIGTREETECH or Autodarts product. Board manual, pinout and 3D models: [bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi)</sub>
