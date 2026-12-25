# evdi za podaljšani zaslon (Safeer OS)

- Modul: upstream DisplayLink/evdi v1.15.1 (paket Ubuntu 1.14.2 se na jedru 7.x ne prevede). Secure Boot mora biti izklopljen, MOK ključa ne uporabljamo.
- Namestitev (enkrat, s svojim računom prek sudo ali pkexec, ne kot root): `sudo packaging/namesti_navidezni_zaslon.sh <pot do evdi.ko>`; potem dodajanje in odstranjevanje monitorja ne zahteva gesla.
- Odjemalec: `evdi-odjemalec.c` (`cc -I<evdi/module> -I<evdi/library> -I<libdrm> evdi-odjemalec.c -L<evdi/library> -levdi -o evdi-odjemalec`), argumenti: `edid.bin [sekunde, 0 = do SIGTERM]`.
- Pravilo odjemalca: po vsaki prevzeti sličici takoj `evdi_request_update` (funkcija `crpaj`), sicer X obstane (jedro: `flip_done timed out`, Xorg v stanju D). Ob spremembi načina `evdi_unregister_buffer` pred sprostitvijo pomnilnika.
- Ustavitev vedno: `xrandr --output X --off`, nato SIGTERM odjemalcu, nato `remove_all` (core/navidezni_zaslon.py).
