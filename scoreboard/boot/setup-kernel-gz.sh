#!/bin/bash
# Packed kernel: the boot loader reads 14 MB instead of 40 MB from the SD card and unpacks it in memory,
# ~0.6 s sooner at every power-on. The normal kernel stays and is used if the packed one is missing or
# does not start. Safe to run again. Run with: sudo bash setup-kernel-gz.sh
# Undo: cp /boot/boot.cmd.before-kernel-gz /boot/boot.cmd; cp /boot/boot.scr.before-kernel-gz /boot/boot.scr
set -e
B=/boot
[ -f $B/Image ] && [ -f $B/boot.cmd ] && command -v mkimage >/dev/null

echo "== 1/3  Packed copy of the kernel ..."
gzip -9 -n -c $B/Image > $B/Image.gz.new
cmp <(gzip -dc $B/Image.gz.new) $B/Image
sync && mv $B/Image.gz.new $B/Image.gz && sync
ls -la $B/Image.gz

echo "== 2/3  Boot script: packed kernel first, the normal one as fallback ..."
if ! grep -q 'Image.gz' $B/boot.cmd; then
  [ -f $B/boot.cmd.before-kernel-gz ] || cp -a $B/boot.cmd $B/boot.cmd.before-kernel-gz
  [ -f $B/boot.scr.before-kernel-gz ] || cp -a $B/boot.scr $B/boot.scr.before-kernel-gz
  python3 - <<'EOF'
p = "/boot/boot.cmd"; s = open(p).read()
old = "load ${devtype} ${devnum} ${kernel_addr_r} ${prefix}Image\n"
assert s.count(old) == 1, "kernel load line not found"
new = """# scoreboard: the packed kernel (15 MB instead of 40 MB from the SD card, unpacked in memory: faster);
# the normal one if it is missing or does not start
if load ${devtype} ${devnum} ${kernel_addr_r} ${prefix}Image.gz; then
\tsetenv kernel_comp_size ${filesize}
\tbooti ${kernel_addr_r} - ${fdt_addr_r}
\techo "Packed kernel did not start - using the normal one"
fi
""" + old
open(p, "w").write(s.replace(old, new))
EOF
  mkimage -C none -A arm -T script -d $B/boot.cmd $B/boot.scr.new >/dev/null
  sync && mv $B/boot.scr.new $B/boot.scr && sync
fi
grep -n 'Image' $B/boot.cmd

echo "== 3/3  A new kernel (system update) gets its packed copy too ..."
cat > /etc/kernel/postinst.d/zz-scoreboard-image-gz <<'HOOK'
#!/bin/sh
# scoreboard: the boot loader starts /boot/Image.gz first - keep it the same kernel as /boot/Image
# (made by setup-kernel-gz.sh). Runs after a kernel package is installed.
[ -f /boot/Image ] || exit 0
gzip -9 -n -c /boot/Image > /boot/Image.gz.new && mv /boot/Image.gz.new /boot/Image.gz || rm -f /boot/Image.gz
exit 0
HOOK
chmod 755 /etc/kernel/postinst.d/zz-scoreboard-image-gz
echo "Done."
