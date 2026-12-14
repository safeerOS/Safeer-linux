# Safeer Browser 1.0.141 · Safeer OS 0.4.101 · Safeer Control 2.1.96

1.0.140 ni bil objavljen; ta izdaja vsebuje tudi njegovo spremembo. / 1.0.140 was not published; this release includes its change.

## Slovenščina
- **Safeer OS, manj pomnilnika:** ko se skrito okno razdelka sprosti, se njegov spletni proces zdaj konča takoj. Prej ga je spletni pogon zadržal v predpomnilniku procesov do 30 minut (meritev na testnem PC: 183 MiB po sprostitvi). Končani proces se ne obnovi kot po sesutju.
- **Varnost (pregled Suricode):** `safeer-os --posnetek` zahteva pot datoteke; prej je brez poti pisal v vedno isto datoteko v skupni mapi /tmp. »Nazaj v Mint« zažene pomožna programa (gsettings, nemo-desktop) s polno potjo, kot drugi zagoni v Safeer OS.

## English
- **Safeer OS, less memory:** when a hidden section window is released, its web process now ends at once. Before, the web engine kept it in its process cache for up to 30 minutes (measured on the test PC: 183 MiB after the release). The ended process is not restored as after a crash.
- **Security (Suricode scan):** `safeer-os --posnetek` requires a file path; without one it used to write to the same file in the shared /tmp folder. "Back to Mint" starts its helper programs (gsettings, nemo-desktop) by full path, like other launches in Safeer OS.

Not tested on a real desktop yet; the release rests on a probe of the web engine, the unit tests and CI.
