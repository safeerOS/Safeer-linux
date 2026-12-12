# Safeer Browser 1.0.138 · Safeer OS 0.4.98 · Safeer Control 2.1.93

## Slovenščina
- **Osebni medijski strežniki:** naslovi 169.254.x.x (samodejni lokalni naslovi, tudi metapodatkovni naslov oblaka) niso več sprejeti kot domače omrežje.
- **Oddaljeni zaslon:** če med odpiranjem izbereš drugo napravo, se zakasnjeno okno prve ne odpre več in njena seja se ustavi.
- **Gledalec zaslona:** napaka starega cevovoda GStreamer ne prekrije stanja nove seje.
- **Gradnja:** preverjanje različic zajame tudi slovenski README.

## English
- **Personal media servers:** addresses on 169.254.x.x (automatic link-local, including the cloud metadata address) are no longer accepted as home network.
- **Remote screen:** if you pick another device while a window is opening, the late window of the first one no longer opens and its session is stopped.
- **Screen viewer:** an error from an old GStreamer pipeline no longer overwrites the state of the new session.
- **Build:** the version check also covers the Slovenian README.

Not changed: redirects from https to http while a radio stream plays are still followed (the player cannot refuse them without breaking some stations).
