# Safeer Browser 1.0.140 · Safeer OS 0.4.100 · Safeer Control 2.1.95

## Slovenščina
- **Safeer OS, manj pomnilnika:** ko se skrito okno razdelka sprosti, se njegov spletni proces zdaj konča takoj. Prej ga je spletni pogon zadržal v predpomnilniku procesov do 30 minut (meritev na testnem PC: 183 MiB po sprostitvi). Končani proces se ne obnovi kot po sesutju.

## English
- **Safeer OS, less memory:** when a hidden section window is released, its web process now ends at once. Before, the web engine kept it in its process cache for up to 30 minutes (measured on the test PC: 183 MiB after the release). The ended process is not restored as after a crash.

Not tested on a real desktop yet; the release rests on a probe of the web engine, the unit tests and CI.
