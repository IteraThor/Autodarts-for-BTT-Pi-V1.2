# Autodarts on the BTT Pi V1.2

Run your [Autodarts](https://autodarts.io) board on a **BIGTREETECH Pi V1.2**. Flash one file, set it up from your phone, play. No computer skills needed.

![Download, flash, power on, Wi-Fi from your phone, sign in, play](assets/steps.svg)

## Why this board?

| **~50 €** | **12 V input** | **40 GPIO pins** |
|---|---|---|
| 1 GB RAM, Wi-Fi, Ethernet, 4× USB | One 12 V supply runs the Pi **and** your 12 V LED strip | Drive LEDs directly, add buttons, fans… |

## What you need

- **BTT Pi V1.2**: [official page](https://github.com/bigtreetech/BTT-Pi)
- **microSD card**, 16 GB or more
- **Power supply**: A **or** B (below)
- **Wi-Fi (2.4 GHz)** or a network cable
- Your Autodarts cameras, a phone, and a computer with an SD card reader

![Power option A: one 12 V supply for the BTT Pi and LED strip. Option B: USB-C 5 V 3 A](assets/power.svg)

---

## 1 · Download

- **Board image:** `autodarts-btt-pi-<date>.img.xz` from the [latest release](https://github.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/releases/latest) (under *Assets*)
- **Flash tool:** [balenaEtcher](https://etcher.balena.io/)

## 2 · Flash the SD card

**balenaEtcher** → *Flash from file* (the `.img.xz`) → *Select target* (your SD card) → **Flash**

> [!TIP]
> SD card not showing on Windows afterwards? Use **Start → Power → Restart** (not Shut down).

## 3 · Power on

SD card in, cameras in, power on. The first start takes **about 3 minutes** (the board sets itself up once).

*Using a network cable? Skip step 4 and open `http://autodarts.local` on a phone or PC in the same network.*

## 4 · Connect to your Wi-Fi

1. On your phone, join the Wi-Fi **`Autodarts-Setup`**.
2. A page opens by itself (like hotel Wi-Fi). If not, open `http://10.42.0.1`.
3. Pick your home Wi-Fi, type its password, tap **Connect**.

Your phone goes back to your home Wi-Fi and the page carries on at **`http://autodarts.local`**.

## 5 · Sign in

Tap **Sign in to Autodarts**: the code is filled in for you. The board then sets itself up:
a new account gets a new board, an account that already has boards gets a choice.

The board checks which cameras are plugged in and picks a resolution that gives a picture on **every** camera.

## 6 · Play

Calibrate once from the page (**Calibrate cameras**), then play.
From now on: power on, and Autodarts starts by itself. It also updates itself after start-up and at night (you can turn this off in the settings).

> [!NOTE]
> Taking the board somewhere else? It remembers every Wi-Fi it has joined. In a new place it opens `Autodarts-Setup` again after a minute. Just repeat step 4.

---

## Board settings

Everything else is on **`http://autodarts.local/settings`**. No screen, keyboard or terminal needed.

| Section | What you can do |
|---|---|
| **Autodarts** | Update now · automatic updates on/off · install any stable or beta version · restart · camera status, resolution and automatic camera check |
| **LED lighting** | On/off, LED settings, link to your Autodarts account |
| **Time** | Sync the board's clock and time zone with your phone |
| **Network** | Saved Wi-Fi networks · connect to a different Wi-Fi |
| **System** | Temperature, memory, storage · update the system · restart · shut down |
| **Remote access** | Optional [Tailscale](https://tailscale.com) to reach the board from anywhere · SSH on/off |
| **Logs** | View or download logs for support |

<details>
<summary><b>Troubleshooting</b></summary>

| Problem | Fix |
|---|---|
| `Autodarts-Setup` doesn't show up | Wait 3 minutes after the first power on · it only opens when the board has no network for a minute |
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
| [`wifi-portal/`](wifi-portal) | Setup Wi-Fi, `autodarts.local` sign-in page and the settings page |
| [`auto-update/`](auto-update) | Autodarts update after start-up and every night (on in the image, switch in the settings) |
| [`sd-image/`](sd-image) | Builds the ready-to-flash image from a working board, with all personal data removed |
| [`setup-autodarts.sh`](setup-autodarts.sh) | Turns a fresh CB1 image into a lean Autodarts board |
</details>

<sub>Community project, not an official BIGTREETECH or Autodarts product. Board manual, pinout and 3D models: [bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi)</sub>
