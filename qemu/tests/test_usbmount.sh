#!/bin/sh
# Run on Linux with the patched Batocera source tree as the first argument.
set -eu
base=${1:?Batocera source tree required}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export tmp
writer=$base/package/batocera/core/batocera-scripts/scripts/batocera-usbmount
reader=$base/board/batocera/fsoverlay/etc/init.d/S11share
paths="s|/var/run/|$tmp/|g; s|/usr/share/usbmount/usbmount|$tmp/mount|g"
sed "$paths" "$writer" > "$tmp/queue"
sed -n '/^# Close the queue/,$p' "$reader" | sed "$paths" > "$tmp/drain"
cat > "$tmp/mount" <<'EOF'
#!/bin/sh
printf '%s\0' "$1" "$ID_FS_LABEL" "$ID_FS_UUID" "$ID_FS_TYPE" "$ID_FS_USAGE" >> "$tmp/$DEVNAME.actual"
EOF
chmod +x "$tmp/mount"
export ID_FS_UUID=abcd ID_FS_TYPE=vfat ID_FS_USAGE=filesystem
export ID_FS_LABEL="Player's card \$(false) *
other line"
for n in $(seq 1 48); do
    action=add
    if [ $((n % 2)) = 0 ]; then action=remove; fi
    printf '%s\0' "$action" "$ID_FS_LABEL" abcd vfat filesystem > "$tmp/$n.expected"
    DEVNAME=$n sh "$tmp/queue" "$action" &
    if [ "$n" = 16 ]; then wait; fi
    if [ "$n" = 32 ]; then sh "$tmp/drain" & fi
done
wait
test -e "$tmp/batocera.share.mounted"
for n in $(seq 1 48); do
    cmp "$tmp/$n.expected" "$tmp/$n.actual"
done
test -z "$(ls -A "$tmp/usbmount.delay")"
