# Safeer Browser 1.0.139 · Safeer OS 0.4.99 · Safeer Control 2.1.94

## Slovenščina
- **Manj pomnilnika v Safeer OS:** zaprto okno razdelka se je samo skrilo, njegov spletni pogled in proces pa sta živela do konca seje (meritev: 4 procesi, 193 MiB po 8 dneh). Skrito okno se zdaj po 10 minutah sprosti, ob ponovnem odprtju se ustvari znova.
- **Sporočila, Zapiski, Safeer Player:** sporočilni kanali ostanejo živi; Zapiski pred sprostitvijo sprožijo shranjevanje čakajočega besedila; Safeer Player se ne sprosti, ko igra, je v premoru ali je vezana vgrajena medijska plast.
- **Popravki po neodvisnem pregledu:** samostojni Player s Spletom ostane, okno se vedno uniči, časovnik ne obstane, mirovanje se vrne po koncu predvajanja, sproščen pogled ne ostane na seznamu pogledov in ne prejema več dogodkov.
- **Paket:** modul skritih pogledov je v paketu Safeer OS (CI je ujel, da je manjkal).
- **Gradnja (CI):** checkout brez shranjenih poverilnic, Dependabot počaka 7 dni, pull request ne zapisuje predpomnilnika, omejitve časa in dovoljenj po poslih. Uporabnikov ne zadeva.

## English
- **Less memory in Safeer OS:** a closed section window was only hidden; its web view and process lived until the end of the session (measured: 4 processes, 193 MiB after 8 days). A hidden window is now released after 10 minutes and created again when reopened.
- **Messages, Notes, Safeer Player:** message channels stay alive; Notes triggers saving of pending text before the release; Safeer Player is not released while playing, paused, or bound to the built-in media layer.
- **Fixes after the independent review:** the standalone Player with Web stays, the window is always destroyed, the timer does not get stuck, idle state returns after playback ends, a released view is removed from the view list and no longer receives events.
- **Package:** the hidden-views module is part of the Safeer OS package (CI caught that it was missing).
- **Build (CI):** checkout without stored credentials, Dependabot waits 7 days, pull requests no longer write the cache, per-job time and permission limits. Does not affect users.

Not tested on a real desktop yet; the release rests on the unit tests and CI.
