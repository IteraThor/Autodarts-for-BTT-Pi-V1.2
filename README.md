# 🎯 Autodarts on the BTT Pi V1.2

Run your [Autodarts](https://autodarts.io) board on a **BIGTREETECH Pi V1.2**. No Linux knowledge needed.

![Download, flash, Wi-Fi, power on, run script, play](assets/steps.svg)

## Why this board?

| 💶 **~50 €** | ⚡ **12 V input** | 🔌 **40 GPIO pins** |
|---|---|---|
| 1 GB RAM, Wi-Fi, Ethernet, 4× USB | One 12 V supply runs the Pi **and** your 12 V LED strip | Drive LEDs directly, add buttons, fans… |

## What you need

- **BTT Pi V1.2**: [official page](https://github.com/bigtreetech/BTT-Pi)
- **microSD card**, 16 GB or more
- **Power supply**: A **or** B 👇
- **Wi-Fi (2.4 GHz)** or a network cable
- Your Autodarts cameras, and a computer with an SD card reader

![Power option A: one 12 V supply for the BTT Pi and LED strip. Option B: USB-C 5 V 3 A](assets/power.svg)

---

## 1 · Download

- **Image:** `CB1_Debian13_minimal_kernel7.0_20260430.img.xz` from [BTT's release page](https://github.com/bigtreetech/CB1/releases/tag/V3.1.0) (under *Assets*)
- **Flash tool:** [balenaEtcher](https://etcher.balena.io/)

## 2 · Flash the SD card

**balenaEtcher** → *Flash from file* (the `.img.xz`) → *Select target* (your SD card) → **Flash**

> [!TIP]
> SD card not showing on Windows afterwards? Use **Start → Power → Restart** (not Shut down).

## 3 · Wi-Fi

Open the **BOOT** drive → **`system.cfg`** in Notepad → edit these lines → save → eject.

![system.cfg: set hostname, WIFI_SSID and WIFI_PASSWD](assets/wifi.svg)

*Using a network cable? Skip this step.*

## 4 · Power on and log in

1. SD card in, cameras in, power on. Wait **3 minutes**.
2. Find the board's address in your router (device **BIGTREETECH-CB1** or your hostname), e.g. `192.168.2.107`.
3. Open **Terminal** (Windows: right-click Start → *Terminal*) and type:

   ```
   ssh root@192.168.2.107
   ```

   Password: **`root`** (nothing shows while typing, that's normal)
4. Follow the wizard: new root password → shell **1** → **create your own user** (e.g. `autodarts`).

> [!NOTE]
> Stuck on *Generating locales…* for over 15 minutes? Close the window and go on. Step 5 fixes it.

## 5 · Run the setup script

Log in **with your new user**, paste this line and press Enter:

```
ssh autodarts@192.168.2.107
```
```
curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash
```

Wait for **All done!** (10–20 min), then `sudo reboot`.

<details>
<summary>Want the Autodarts <b>beta</b>? · What does the script do?</summary>

Beta instead of stable:

```
curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash -s -- --beta
```

The [script](setup-autodarts.sh): fixes language settings → removes what Autodarts doesn't need (Bluetooth, VPN, auto-updates…) → updates the system → installs Autodarts headless and starts it with the board.
</details>

## 6 · Play 🎯

Open **`http://<board-address>:3180`** on your phone or PC, link the board to your Autodarts account, calibrate, play.
From now on: power on, and Autodarts starts by itself.

---

<details>
<summary>🔄 <b>Updating</b></summary>

Log in (step 5) and run:

```
sudo apt update && sudo apt upgrade -y && autodarts update
```
</details>

<details>
<summary>🛠️ <b>Troubleshooting</b></summary>

| Problem | Fix |
|---|---|
| Board not in the router | Wait longer · check `system.cfg` (no `#`, quotes kept) · Wi-Fi must be 2.4 GHz · try a cable |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Run `ssh-keygen -R 192.168.2.107` (your address), log in again |
| *Run this as your normal user* | Log in with your new user, not `root` |
| Autodarts page won't open | Wait a minute after reboot · don't forget `:3180` |
</details>

## Coming next

💡 **LED lighting** straight from GPIO pin 19, with no WLED controller needed. Ideas and pull requests are welcome!

<sub>Community guide, not an official BIGTREETECH or Autodarts product. Board manual, pinout and 3D models: [bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi)</sub>
