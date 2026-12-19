# Safeer Browser 1.0.146 · Safeer OS 0.4.106 · Safeer Control 2.1.101

## Slovenščina
- **Medijski center, globina ozadja:** ozadje izpostavljenega filma ali serije se počasi in rahlo premika v globino (ne ob nastavitvi zmanjšanega gibanja in ko okno ni vidno). Globino oceni računalnik sam, slika ne gre nikamor. Model (približno 99 MB) se ob prvi rabi prenese z naše izdaje na GitHubu in pred uporabo preveri; v paketu deb in Flatpaku je pogon zanj priložen (paket deb zato zahteva še python3-numpy), v AppImage učinka ni.
- **Programi na telefonu ali TV prek Linka:** program, odprt na ločenem zaslonu, se na napravi pokaže takoj, ne več kot črn zaslon. Na računalnikih s starejšo Intelovo grafiko (gonilnik i965) slika ne utripa več, ker ta zaslon tam kodira procesor.
- **Varnost:** merjenje zaslona za Link (xdotool), ponovna postavitev doka ob spremembi ločljivosti (safeer-cinnamon) in preverba nameščene različice v Safeer Control (dpkg-query) zaženejo program iz sistemskih map, ne prek poti PATH.

## English
- **Media center, background depth:** the backdrop of the featured film or series slowly and gently moves in depth (not with the reduced-motion setting and not while the window is hidden). The computer estimates the depth itself; the picture goes nowhere. The model (about 99 MB) is downloaded on first use from our release on GitHub and checked before use; the deb and Flatpak packages include the runtime for it (the deb therefore also requires python3-numpy); the AppImage has no effect.
- **Programs on a phone or TV over Link:** a program opened on the separate screen shows on the device at once instead of a black screen. On computers with older Intel graphics (i965 driver) the picture no longer flickers, because that screen is encoded on the processor there.
- **Security:** measuring the screen for Link (xdotool), placing the dock again after a resolution change (safeer-cinnamon) and checking the installed version in Safeer Control (dpkg-query) start the program from system directories, not through PATH.
