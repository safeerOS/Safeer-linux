# Safeer Browser 1.0.136 · Safeer OS 0.4.96 · Safeer Control 2.1.91 · Safeer Cinnamon 1.2.4

## Slovenščina
- **Tekoče pretakanje zaslona na TV brez zastojev:** optimiziran kazalec miške, odpravljene zanke `izpust_meja` in `izpust_zastoj` ob 1080p60 IDR sunkih ter varnejše preklapljanje procesa slike.
- **Delovni prostori (Mission Control) in Cinnamon 6 dodatek `prostori@safeer.si`:** pregled oken (Exposé), premikanje oken med prostori s povleci-in-spusti ter klikljiv gumb `⊞ 1/N` v zgornjem pultu.
- **Zasloni na QML namizju in v aplikaciji Safeer OS:** izboljšana razporeditev gumbov v `Zasloni.qml` brez prekrivanja v vseh 6 jezikih ter polna podpora za razporeditev zaslonov, podaljšani navidezni zaslon in deljenje zaslona na naprave neposredno v aplikaciji Safeer OS.
- **Safeer Link (stanje poti):** odpravljeni podvojeni in zastareli zapisi »Prek releja« ob živi lokalni povezavi v `_global_link_stanje`.
- **Varnostni in pregledni popravki (`PREGLED-136`, `PREGLED-137`, `PREGLED-138`):** varnejše zakrivanje skrivnosti, zaklep zrcala skrivnosti in utrjeni testi.

## English
- **Smooth PC-to-TV screen streaming without stalls:** optimized mouse cursor pipeline, fixed `izpust_meja` and `izpust_zastoj` stall loops on 1080p60 IDR bursts, and safer encoder restart handling.
- **Workspaces (Mission Control) & Cinnamon 6 `prostori@safeer.si` extension:** Exposé window grid, drag-and-drop between workspaces, and a clickable `⊞ 1/N` top-panel button.
- **Screens panel on QML Desktop and inside the Safeer OS app:** improved dynamic chip row layout in `Zasloni.qml` with no overlap across all 6 languages, plus full physical layout, extended virtual screen, and per-device screen sharing directly inside the Safeer OS app.
- **Safeer Link route display:** fixed duplicate/stale relay entries alongside active local connections in `_global_link_stanje`.
- **Security and audit fixes (`PREGLED-136`, `PREGLED-137`, `PREGLED-138`):** secret masking, secret-mirror locking, and expanded regression tests.
