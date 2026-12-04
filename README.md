# Autodarts on the BTT Pi V1.2

A step-by-step guide to run your [Autodarts](https://autodarts.io) board on a **BIGTREETECH Pi V1.2** (BTT Pi). No Linux knowledge needed: you flash an SD card, type a few lines, and one script does the rest.

---

## Why the BTT Pi?

- **Cheap.** About 50 € for a board with 1 GB RAM, Wi-Fi, Ethernet and 4 USB ports.
- **12 V power input.** Besides USB-C (5 V), the BTT Pi has a screw terminal for **12–24 V**. Your whole dartboard setup can then run from **one 12 V power supply**: the Pi and your lights. Use a 12 V WS281x LED strip and even the lighting runs on the same supply, with no separate WLED controller.
- **40 GPIO pins** in the familiar Raspberry Pi layout. You can drive an LED strip directly, add buttons, a fan, sensors… there's plenty of room for ideas.
- **Runs Autodarts headless.** The board does nothing but Autodarts. You control everything from the Autodarts website on your phone, tablet or PC.

---

## What you need

| | Item | Notes |
|---|---|---|
| ✅ | **BTT Pi V1.2** | Official page: [github.com/bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi) |
| ✅ | **microSD card**, 16 GB or more | A brand card (SanDisk, Samsung…), class A1 or better. 32 GB is a good size. |
| ✅ | **Power supply**, one of: | |
| | • **12 V DC** power supply | Wired to the green **POWER IN** screw terminal (12–24 V). Best choice if you also power LED lights with it: one supply for everything. |
| | • **USB-C 5 V** power supply | **5 V**, at least 3 A (the board needs 2 A, the cameras draw extra). A good phone charger or Raspberry Pi power supply. Simplest option if you don't use 12 V lights. |
| ✅ | **Network** | Wi-Fi (**2.4 GHz only**) or an Ethernet cable to your router. |
| ✅ | **Your Autodarts cameras** | Plugged into the BTT Pi's USB ports. |
| ✅ | **A computer** with an SD card reader | Windows, Mac or Linux, for flashing the card once. |

> ⚠️ **Use only one power input at a time.** Either the screw terminal or USB-C, not both. On the screw terminal, check **+ and –** twice before switching on.

---

## Step 1 – Download

1. **The operating system:** download `CB1_Debian13_minimal_kernel7.0_20260430.img.xz` from BIGTREETECH's official release page:
   👉 [github.com/bigtreetech/CB1/releases/tag/V3.1.0](https://github.com/bigtreetech/CB1/releases/tag/V3.1.0) (under **Assets**).
   Use the **minimal** image. It has no desktop, which leaves more power for Autodarts.
2. **The flashing tool:** [balenaEtcher](https://etcher.balena.io/) (free).

You don't need to unzip the `.img.xz` file. balenaEtcher handles it.

## Step 2 – Flash the SD card

1. Put the microSD card into your computer.
2. Open **balenaEtcher** → **Flash from file** → choose the `.img.xz` file.
3. **Select target** → your SD card (check the size, so you don't pick another drive!).
4. Click **Flash** and wait until it says *Flash Complete*.

> 💡 **Windows: the SD card doesn't show up after flashing?** Windows sometimes doesn't really restart when *Fast Startup* is on. Choose **Start → Power → Restart** (not Shut down), then plug the card in again.

## Step 3 – Wi-Fi and name (before the first start)

Skip this step if you use an Ethernet cable.

1. After flashing, your computer shows a drive called **BOOT**. Open it.
2. Open the file **`system.cfg`** with Notepad (Mac: TextEdit).
3. Find these lines, remove the `#` at the start, and fill in your Wi-Fi name and password:

   ```
   WIFI_SSID="Your Wi-Fi name"
   WIFI_PASSWD="Your Wi-Fi password"
   ```

4. Optional: give the board a name. Remove the `#` before `hostname` and change it:

   ```
   hostname="autodarts"
   ```

5. Save the file and **safely eject** the SD card.

## Step 4 – First start

1. Put the SD card into the BTT Pi.
2. Connect the cameras and the power supply. The board starts by itself (there is no power button).
3. Wait about **2–3 minutes**.
4. **Find the board's IP address:** open your router's web page (e.g. `192.168.1.1` or `fritz.box`) and look for a new device called **BIGTREETECH-CB1** (or the name you set). Note its address, e.g. `192.168.2.107`.

## Step 5 – Log in and create your user

You log in "remotely" from your computer with **SSH**. It's built into Windows 10/11, macOS and Linux.

1. Open a terminal:
   - **Windows:** right-click **Start** → **Terminal** (or *Windows PowerShell*)
   - **Mac:** open **Terminal** from Launchpad
2. Type this, using **your** board's address:

   ```
   ssh root@192.168.2.107
   ```

   Type `yes` if you're asked whether to trust the device.
3. The password is **`root`**. Nothing appears while you type passwords. That's normal.
4. A short first-start wizard follows:
   - Set a **new root password** (twice).
   - Choose the shell: press **1** (bash).
   - **Create your own user.** For example, user name `autodarts` and a password you'll remember. Real name: anything.
   - Answer any language or time-zone questions with Enter.

> ⏳ It may print *"Generating locales…"* for a long time. That's a known hiccup of the image. Give it up to 15 minutes. If it still doesn't continue, close the window and carry on with Step 6. The setup script repairs this.

## Step 6 – Run the setup script

1. Log out (`exit`) and log in again **with your new user** (not root):

   ```
   ssh autodarts@192.168.2.107
   ```

2. Copy this line, paste it into the terminal (right-click pastes in Windows Terminal) and press Enter:

   ```
   curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash
   ```

   You'll want the **beta** version of Autodarts instead? Use this line:

   ```
   curl -fsSL https://raw.githubusercontent.com/IteraThor/Autodarts-for-BTT-Pi-V1.2/main/setup-autodarts.sh | bash -s -- --beta
   ```

3. Enter your password once when asked. Then wait **10–20 minutes** until it says **All done!**

   What the script does ([read it here](setup-autodarts.sh)):
   - Repairs the language settings the first start sometimes gets wrong.
   - Switches off and removes things Autodarts doesn't need (Bluetooth, VPN, network drives, automatic updates…), so the board's power goes to Autodarts.
   - Updates the system.
   - Installs Autodarts in **headless** mode (no screen needed) and makes it start automatically with the board.

4. Restart the board:

   ```
   sudo reboot
   ```

## Step 7 – Connect to Autodarts

1. After about a minute, open this on any phone, tablet or PC in your network:
   **`http://<board-address>:3180`**, e.g. `http://192.168.2.107:3180`
2. Follow the Autodarts steps there to link the board to your account and calibrate your cameras.
3. Play on [play.autodarts.io](https://play.autodarts.io) as usual. 🎯

From now on, just switch the power on. Autodarts starts by itself.

---

## Keeping it up to date

Every few weeks, log in (Step 6.1) and run:

```
sudo apt update && sudo apt upgrade -y && autodarts update
```

## Troubleshooting

| Problem | What to do |
|---|---|
| The board doesn't appear in the router | Wait 3 more minutes. Check `WIFI_SSID`/`WIFI_PASSWD` in `system.cfg` (no `#` in front, quotes kept). Your Wi-Fi must be **2.4 GHz**. Try an Ethernet cable. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` when logging in | The board created new keys after its first start. Run `ssh-keygen -R 192.168.2.107` (your address), then log in again. |
| `Permission denied` when logging in | Check the user name and the address. Passwords are case-sensitive. |
| The script says *run this as your normal user* | Log in with the user you created (Step 5), not `root`. |
| Is the board on? | The LEDs on the board light up when it has power. |
| Autodarts page doesn't open | Wait a minute after the restart. Check the address and the port `:3180`. |

---

## What's next

The BTT Pi still has plenty of room for more:

- **Lights:** a 12 V WS281x LED strip can be driven straight from GPIO pin 19, with no extra controller. A guide is coming.
- **Your idea here:** buttons, fans, displays… the 40-pin GPIO header uses the Raspberry Pi layout. Pull requests and ideas are welcome!

## Links

- BTT Pi V1.2: manual, pinout and 3D models (for cases): [github.com/bigtreetech/BTT-Pi](https://github.com/bigtreetech/BTT-Pi)
- Operating system (CB1 images): [github.com/bigtreetech/CB1](https://github.com/bigtreetech/CB1)
- Autodarts: [autodarts.io](https://autodarts.io) · [docs.autodarts.io](https://docs.autodarts.io)

*This is a community guide and not an official BIGTREETECH or Autodarts product.*
