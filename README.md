# cjs 115.2: izris med čiščenjem pomnilnika

cjs 115.2 (Linux Mint 22.3) zavrača klice JavaScripta od začetka pometanja do konca celotnega postopnega čiščenja,
tudi med koraki, ko pogon miruje. Cinnamon zato lahko za nekaj sekund neha risati okna.
Popravek je prenos spremembe GNOME gjs 4e53510fbc (24. 8. 2024) na cjs 115.2: preveri se dejansko stanje pogona.
Dodano je varovalo za klice z drugih niti (GNOME gjs b53421bfc8).

Veja samo zgradi paket za preizkus. Ni izdaja in ni namenjena namestitvi.
Licenca vira: cjs (MIT/LGPL), glej https://github.com/linuxmint/cjs
