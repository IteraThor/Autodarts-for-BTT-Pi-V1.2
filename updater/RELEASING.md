# Publishing a board software update

Boards check this repository's **latest release** once a day (and when someone taps *Check now*).
A release is an update when it has these two files under *Assets*:

| File | What it is |
|---|---|
| `release.json` | Version, checksum, size, the oldest SD card image it works on (`min_image`) and a short note |
| `autodarts-btt-<version>.tar.gz` | The scoreboard, settings page, boot picture, updater and Autodarts auto-update |

## Steps

1. Test the change on a board.
2. On the PC, in the repository folder, build the scoreboard program for the board, then pack:
   ```
   cd scoreboard-rs && cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.36 && cd ..
   py updater/make-release.py 1.0.1 --notes "What changed, in one line"
   ```
   (make-release refuses a missing or out-of-date build; tools: see `scoreboard-rs/PLAN.md`.)
   The two files are written to `dist/1.0.1/`. Personal files (sign-ins, last game, logs) are never packed.
3. On GitHub: *Releases* → *Draft a new release* → tag `v1.0.1` → drag both files from `dist/1.0.1/` into *Assets*
   → leave *Set as the latest release* ticked → *Publish release*.

Boards show **Update ready** within a day; tapping *Update* installs it in about 20 seconds.
If the new version does not start, the board goes back to the previous one by itself.

## Good to know

- **Versions only go up.** Boards install a release only when its version is higher than their own.
- **A new SD card image** goes into a release as a third file (`.img.xz`). Software-only releases don't need it:
  the README sends people to the newest release that has an image, and the board updates itself after that.
- **`min_image`** (default: the first image, `2026-12-14`): raise it with `--min-image YYYY-MM-DD` only if the
  update needs something that only a newer image has. Older boards then show "needs a newer SD card image"
  instead of installing.
- **What an update can change:** everything in the package, plus what its `install.sh` sets up (services, the
  settings page, the boot picture). The kernel and boot loader are held back from system updates on purpose:
  a new kernel would undo the fast start, so those only change with a new image.
- **Trying an update before publishing it:** copy the two files to the board, serve them with
  `python3 -m http.server 8765 --bind 127.0.0.1` in that folder, then
  `sudo python3 /opt/autodarts-btt/current/updater/autodarts-btt-update.py install --source http://127.0.0.1:8765/`.
