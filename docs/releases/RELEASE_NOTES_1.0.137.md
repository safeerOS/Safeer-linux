# Safeer Browser 1.0.137 · Safeer OS 0.4.97 · Safeer Control 2.1.92

## Slovenščina
- **Povezovanje naprav:** s 6-mestno kodo ali kodo QR; za kodo QR mora imeti središče na drugi napravi novo različico Safeerja (Android TV 2.1.240 / Safeer OS 0.5.118 ali novejšo).
- **Zaslon prek Global Linka:** naprave, ki niso telefon, niso več omejene na telefonsko ločljivost; višja bitna hitrost; zanesljivejše ponovno povezovanje.
- **Medijsko središče, programi in Datoteke:** popravki napak, krajevne datoteke, sporočilo ob sesutju programa po zagonu.
- **Varnost:** strožje preverjanje naslovov in preusmeritev, branje XML, parjenje in zaslonske seje.

### Spremembe obnašanja
- »x« na domačem zaslonu odstrani tudi priljubljeno.
- Preusmeritve s https na http za radio in plakate so zavrnjene.
- Viri z naslovom 169.254.x.x so zavrnjeni; imena `.local` in `.lan` po http se vežejo na domače naslove.
- Pretrgana povezava zaslona se samodejno obnovi (največ trikrat).

## English
- **Device pairing:** 6-digit code or QR; QR needs a recent Safeer hub on the other device (Android TV 2.1.240 / Safeer OS 0.5.118 or newer).
- **Screen over Global Link:** devices other than phones are no longer limited to phone resolution; higher bitrate; more reliable reconnecting.
- **Media center, programs and Files:** bug fixes, local files, a notice when a program crashes after launch.
- **Security:** stricter checks of addresses and redirects, XML parsing, pairing and screen sessions.

### Behaviour changes
- "x" on the home screen also removes the favourite.
- Redirects from https to http are refused for radio and posters.
- Sources on 169.254.x.x are refused; `.local` and `.lan` names over http are bound to home addresses.
- A dropped screen connection reconnects automatically (up to three times).
