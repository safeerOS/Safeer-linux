#!/bin/sh
# Safeer OS: podaljsani (navidezni) zaslon prek evdi 1.15.1. Zazeni ENKRAT kot root (pkexec/sudo).
# Po tem navidezni monitor dodaja in odstranjuje navaden uporabnik, brez gesla in brez pogovornih oken.
# Secure Boot mora biti izklopljen (mokutil --sb-state); MOK kljuca ne uporabljamo.
# Argument 2 (neobvezno): pot do libevdi.so.1.15.1 iz istega izvora; namesti se v /usr/local/lib (ldconfig), da jo odjemalec najde.
# Argument 1: pot do evdi.ko (upstream DisplayLink/evdi v1.15.1, ne paket Ubuntu 1.14.2 - ta se na jedru 7.x ne prevede).
set -eu
KO="${1:?pot do evdi.ko}"
test "$(id -u)" = 0 || { echo "potreben root" >&2; exit 1; }
mokutil --sb-state 2>/dev/null | grep -qi "disabled" || { echo "Secure Boot ni izklopljen: modul brez podpisa se ne bo nalozil" >&2; exit 2; }
MAPA="/lib/modules/$(uname -r)/extra"
mkdir -p "$MAPA"
install -m644 "$KO" "$MAPA/evdi.ko"
depmod -a
if [ -n "${2:-}" ]; then
    install -m644 "$2" /usr/local/lib/libevdi.so.1.15.1
    ln -sf libevdi.so.1.15.1 /usr/local/lib/libevdi.so.1
    ldconfig
fi
printf 'drm_kms_helper\ndrm_ttm_helper\nevdi\n' > /etc/modules-load.d/safeer-evdi.conf
printf 'options evdi initial_device_count=0\n' > /etc/modprobe.d/safeer-evdi.conf
# sysfs add/remove_all: pisanje za skupino aktivnega uporabnika (ob zagonu modula)
cat > /etc/systemd/system/safeer-evdi-pravice.service <<'UNIT'
[Unit]
Description=Safeer: pisanje v evdi add/remove_all za uporabnika
After=systemd-modules-load.service
ConditionPathExists=/sys/devices/evdi/add
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'u=$(head -n1 /etc/safeer-evdi-uporabniki 2>/dev/null); test -n \"$u\" && chown $u:video /sys/devices/evdi/add /sys/devices/evdi/remove_all && chmod 0660 /sys/devices/evdi/add /sys/devices/evdi/remove_all'
[Install]
WantedBy=multi-user.target
UNIT
# uporabnik, ki je skripto zagnal prek pkexec/sudo, dobi pisanje takoj (chown na sysfs; ACL v sysfs ne delujejo)
UPORABNIK="$(getent passwd "${PKEXEC_UID:-${SUDO_UID:-}}" | cut -d: -f1)"
test -n "$UPORABNIK" && echo "$UPORABNIK" >> /etc/safeer-evdi-uporabniki && sort -u -o /etc/safeer-evdi-uporabniki /etc/safeer-evdi-uporabniki
systemctl daemon-reload
modprobe drm_kms_helper
modprobe drm_ttm_helper
modprobe evdi 2>/dev/null || insmod "$MAPA/evdi.ko"
systemctl enable safeer-evdi-pravice.service
systemctl restart safeer-evdi-pravice.service
ls -l /sys/devices/evdi/add /sys/devices/evdi/remove_all
echo "Safeer evdi: pripravljeno"
