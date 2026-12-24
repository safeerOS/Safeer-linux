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
# Samo UID:GID v stevilkah (zapise jih namestitev): brez razresevanja imen (NSS) in brez zastavic ali vec argumentov
# v chown; kar ni tako, enota glasno zavrne (sporocilo v dnevniku), da napaka ni tiha.
ExecStart=/bin/sh -c 'u=$(head -n1 /etc/safeer-evdi-uporabniki 2>/dev/null); case \"$u\" in *:*) ;; *) u=;; esac; case \"$u\" in \"\"|*[!0-9:]*|:*|*:|*:*:*) echo \"safeer-evdi: v /etc/safeer-evdi-uporabniki ni UID:GID\" >&2; exit 1;; esac; chown \"$u\" /sys/devices/evdi/add /sys/devices/evdi/remove_all && chmod 0660 /sys/devices/evdi/add /sys/devices/evdi/remove_all'
# Utrditev: root samo s CAP_CHOWN (chown) in CAP_FOWNER (chmod po chown datoteke, ki ni vec rootova).
# /sys mora ostati zapisljiv, zato brez ProtectKernelTunables; ProtectSystem=strict /sys pusti pri miru. Brez
# PrivateNetwork: ta lahko /sys priklopi znova; omrezje zapre ze RestrictAddressFamilies=AF_UNIX.
CapabilityBoundingSet=CAP_CHOWN CAP_FOWNER
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_UNIX
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
ProtectProc=invisible
ProcSubset=pid
RestrictNamespaces=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
# uporabnik, ki je skripto zagnal prek pkexec/sudo, dobi pisanje takoj (chown na sysfs; ACL v sysfs ne delujejo)
# Ena vrstica UID:GID (skupina video), prepisana: enota bere samo prvo vrstico in imen ne razresuje.
LASTNIK_UID="${PKEXEC_UID:-${SUDO_UID:-}}"
VIDEO_GID="$(getent group video | cut -d: -f3)"
if [ -n "$LASTNIK_UID" ] && [ -n "$VIDEO_GID" ]; then
    printf '%s:%s\n' "$LASTNIK_UID" "$VIDEO_GID" > /etc/safeer-evdi-uporabniki
    chown root:root /etc/safeer-evdi-uporabniki
    chmod 0644 /etc/safeer-evdi-uporabniki
else
    # Zagon kot root brez sudo/pkexec: lastnika ne poznamo; star zapis (ime) enota zavrne.
    echo "Opozorilo: zazeni prek sudo ali pkexec, sicer navidezni zaslon ostane samo za root" >&2
fi
systemctl daemon-reload
modprobe drm_kms_helper
modprobe drm_ttm_helper
modprobe evdi 2>/dev/null || insmod "$MAPA/evdi.ko"
systemctl enable safeer-evdi-pravice.service
systemctl restart safeer-evdi-pravice.service
ls -l /sys/devices/evdi/add /sys/devices/evdi/remove_all
echo "Safeer evdi: pripravljeno"
