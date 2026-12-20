# Safeer Browser za Linux

Hiter, lahek brskalnik z zasebnostjo na prvem mestu za Linux Mint, Ubuntu in Debian — nativni GTK4
in WebKitGTK 6.0 z našimi popravki pogona, zato se odpre v trenutku in pusti ventilatorje pri miru.

[![Licenca](https://img.shields.io/badge/Licenca-AGPL_3.0_%2B_komercialna-blue?style=flat-square)](LICENSE)
[![Platforma](https://img.shields.io/badge/Platforma-Linux_Mint_%7C_Ubuntu_%7C_Debian-87cf3e?style=flat-square)](#zahteve)
[![Paketi](https://img.shields.io/badge/Paketi-deb_%7C_Flatpak-cyan?style=flat-square)](../../releases/latest)

English: [README.md](README.md) · Spletna stran: [safeer.si](https://safeer.si)

> **Safeer je varnostna plast, ne jamstvo.** Zmanjša izpostavljenost in blokira znane grožnje.
> Pred vsakim novim ali neznanim napadom te ne more zaščititi.

---

## Trenutna različica

| | |
|---|---|
| **Safeer Browser za Linux** | **1.0.149** — oznaka [`v1.0.149`](../../releases/tag/v1.0.149) |
| **Safeer OS za Linux** (s Safeer Control 2.1.103) | **0.4.109** — ista izdaja |
| Različice v kodi | `packaging/VERSION`, `packaging/VERSION_OS`, `packaging/VERSION_CONTROL` (preveri jih `packaging/check_version.py`) |
| Kaj je novega | [CHANGELOG.md](CHANGELOG.md) · vse različice: [docs/releases/](docs/releases/) |
| Prenos | [safeer.si](https://safeer.si/#prenosi) · [GitHub Releases](../../releases/latest) |

Druge različice: Windows 1.0.51 v [safeerOS/Safeer-windows](https://github.com/safeerOS/Safeer-windows) ·
brskalnik za Android TV 2.1.215, Safeer OS 0.5.93 za TV, tablico in telefon ter Safeer Predvajalnik 0.2.77 v
[safeerOS/Android-tv](https://github.com/safeerOS/Android-tv) · brskalnik za telefon v
[safeerOS/Mobile-android](https://github.com/safeerOS/Mobile-android).

## Kaj zna

**Nativni GTK4, naš WebKit.** Nativni GTK4 z WebKitGTK 6.0 — brez Electrona, brez drugega
brskalniškega pogona, brez posodabljalnika v ozadju. Flatpak in paketi .deb prinesejo WebKitGTK 2.54.2,
zgrajen s Clangom 22, ThinLTO in optimizacijo po profilu (v paketih .deb še z BOLT), utrjen kot paket
distribucije ([packaging/webkit](packaging/webkit)). Oba popravka pogona, ki smo ju nosili sami, sta del
WebKitGTK 2.54.2: plasti z backdrop-filter v kompozitorju Skia se ne izrisujejo več 2ⁿ-krat (naš popravek,
324100@main), utišan video MediaSource izven vidnega polja pa tokov ne pušča več obtičanih v »nalaganju«
(323810@main), zato pogon gradimo iz nespremenjenega gorvodnega izvora.

**Isti pogon kot Safeer OS.** Brskalnik in Splet v Safeer OS sta ena koda: vsaka izboljšava spleta je
takoj v obeh.

**Klepeti in pošta ob strani.** Stranska plošča ima spletne klepete in pošto (WhatsApp, Messenger,
Telegram, Gmail …) z istega seznama kot Sporočila v Safeer OS, prijavljene z isto sejo kot zavihki in
z isto zaščito. Število neprebranih pove naslov strani.

**Zaščiten video.** Safeer DRM, pomočnik, ki je del paketa in se zažene le ob potrebi, predvaja video z
Widevine (Netflix, Disney+ …) v zavihku brskalnika, pogon strani pa ostane v celoti v peskovniku. Googlov modul
Widevine se ob prvem zaščitenem videu samodejno prenese z Googlovih strežnikov.

**Krajevni ščit pred grožnjami.** Botnetni C2, gostitelji zlonamerne kode in lažno
predstavljanje iz virov abuse.ch (Feodo Tracker, URLhaus, ThreatFox) in Phishing Army, ujeti
lokalno v O(k) prek obrnjenega domenskega drevesa. Za to odločitev se o tvojem brskanju nikamor
ne pošlje nič. Seznam pride kot podpisan vir (Ed25519) po prvem zagonu; dokler ni prenesen,
velja le majhen vgrajen zasilni seznam.

**Blokirani oglasi in sledilci**, blokirani piškotki tretjih oseb, sledilni parametri
odstranjeni iz povezav, brez telemetrije. Privzeti iskalnik je DuckDuckGo.

**Nezaželena pojavna okna blokirana, prijavna ostanejo.** Stran lahko odpre okno le po tvojem
kliku. Okno, ki ga skripta odpre na drugo stran, je blokirano z vrstico, kjer ga lahko vseeno odpreš
ali stran vedno dovoliš; prijavna in plačilna okna (Google, Microsoft, Apple, PayPal, `/login`,
`/oauth` …) in okna iste strani se vedno odprejo, z ohranjeno povezavo do strani, zato »Prijava z …«
deluje.

**Varni prenosi.** Datoteke gredo v mapo Prenosi pod imenom, ki ga da strežnik, nikoli ne prepišejo
obstoječe, programi in namestitveni paketi (`.deb`, `.AppImage`, `.exe`, `.sh` …) pa se prenesejo
šele po tvoji potrditvi.

**Povezave na druge programe vprašajo.** `mailto:`, `magnet:`, `zoommtg:` in podobne odpre program na
tvojem računalniku po potrditvi; »vedno« si brskalnik lahko zapomni za vsako stran.

**Šifriran DNS** prek HTTPS (izbereš Quad9, AdGuard, Cloudflare, Google, svoj strežnik ali izklop) z
delujočim HTTP/2 in brez tihega preklopa na navadni DNS ob napaki. Ponudnikoma, ki ju dosežemo po imenu
(Quad9, AdGuard), se naslov strežnika enkrat poišče prek sistemskega DNS; Cloudflare in Google dosežemo
po IP. Najprej se vpraša za naslov IPv4 (zapis A), IPv6 (AAAA) le, če ga stran nima.

**Predvajanje v ozadju.** Glasba in podkasti tečejo naprej ob menjavi zavihkov, z dovolj nizko
porabo procesorja, da prenosnik ostane tih.

**Uvoz zaznamkov z enim klikom.** Bere profile Firefoxa (`places.sqlite`) ter Chrome, Brave in
Chromium (`Bookmarks`) neposredno, združi brez podvojitev, zna pa tudi uvoz iz izvoza Netscape
HTML za vse ostalo.

**Bližnjice, ki jih že poznaš.** `Ctrl+T`, `Ctrl+W`, `Ctrl+Shift+T`, `Ctrl+Tab`,
`Ctrl+1`…`Ctrl+9`, `Alt+Home` ter `Ctrl+B` in `Ctrl+Shift+B` za vrstico in meni priljubljenih.

**Dostojen sostanovalec na namizju.** S seboj prinese AppStream metainfo, zato se pravilno
pokaže v Upravitelju programov, namesti zaganjalnik pod Internet, se registrira kot alternativni
spletni brskalnik in nikoli na skrivaj ne prevzame vloge privzetega brskalnika — če ga hočeš
imeti za privzetega, je tu `safeer --set-default`.

## Usenet

- Safeer je odjemalec, kot bralnik novic. Za svoj račun pri ponudniku Useneta, za vsebino in za zakonito uporabo si
  odgovoren sam.
- Noben indeksator NZB ni vnaprej nastavljen in Safeer nobenega ne priloži. Dodaš svojega (naslov Newznab in ključ API).
- Podprt je poljuben ponudnik NNTP prek ene splošne nastavitve: strežnik, vrata, TLS, uporabnik, geslo in število
  povezav.
- Z lastnim pogonom Usenet se vse zgodi na tvoji napravi: Safeer se poveže samo s tvojim indeksatorjem in tvojim
  ponudnikom NNTP (privzeto prek TLS). Nič ne gre na strežnik Safeer ali v drug oblak.
- Safeer ne daje priporočil glede vsebine ali ponudnika.

Stanje: lasten pogon Usenet (NNTP neposredno z naprave) je v razvoju in še ni v izdaji. Do takrat Usenet predvaja
storitev debrid, ki jo nastaviš sam - takrat gresta datoteka NZB in predvajanje prek te storitve.

## Namestitev

[![Izdaja](https://img.shields.io/badge/Release-v1.0.149-2dd4bf?style=flat-square)](../../releases/tag/v1.0.149)

Zadnja izdaja: **v1.0.149** — [opombe izdaje in prenosi](../../releases/tag/v1.0.149)

```bash
# Debian, Ubuntu, Linux Mint
sudo apt install ./safeer-browser_1.0.149_amd64.deb
```


Prenesi iz [Izdaj](../../releases/latest). Od 1.0.132 ima vsaka izdaja `.deb` in Flatpak, oba z našim spletnim
pogonom. AppImage je začasno ustavljen: do 1.0.131 je nosil WebKitGTK in libsoup sistema gradnje, ne našega; vrne se,
ko bo nosil naš spletni pogon.

```bash
# Debian / Ubuntu / Linux Mint (ena datoteka: spletni pogon je vgrajen, od 1.0.129)
sudo apt install ./safeer-browser_<verzija>_amd64.deb

# Flatpak
flatpak install ./Safeer-Browser-<verzija>-x86_64.flatpak
```

Ali pa v upravitelju datotek dvoklikni datoteko `.deb` (1.0.128 je imela še ločen paket `safeer-webkit`: najprej tega).

`.deb` in **Flatpak** imata naš WebKitGTK 2.54 in libsoup 3.8 (gradnja s Clangom in ThinLTO, s popravki
Safeerja); `.deb` ju hrani v `/usr/lib/safeer-webkit` (vgrajen v vsak paket Safeer; namesti se enkrat in je skupen s
Safeer OS: drugi paket Safeer isto gradnjo zazna in je ne namesti ponovno) in WebKitGTK sistema ne zamenja. Če sta nameščena `.deb` in
Flatpak, ukaz `safeer` zažene Flatpak (iste nastavitve, prijave in zaznamki). Vsi paketi so narejeni
samo za x86_64 (amd64).

Preveri, kaj si prenesel, s `SHA256SUMS` iz iste izdaje:

```bash
sha256sum -c --ignore-missing SHA256SUMS
```

Vsote ujamejo poškodovan prenos. Od 1.0.147 je ob izdaji tudi `SHA256SUMS.sig`: surov podpis Ed25519,
natanko 64 bajtov, čez natanko bajte datoteke `SHA256SUMS` (`openssl pkeyutl -sign -rawin`). Ta podpis
preveri Lina, preden posodobi Safeer OS. Podpis ne krije datoteke, ki v `SHA256SUMS` ni navedena.

**Safeer Control** — ta računalnik poveže s telefonom ali televizorjem Safeer prek tvojega omrežja — je
del obeh paketov Safeer OS v isti izdaji: namiznega okolja `safeer-os_<verzija>_amd64.deb` (Safeer OS,
Control in videz Safeer Cinnamon) in aplikacije v oknu za vsako namizje `safeer-os-app_<verzija>_amd64.deb`
(Safeer OS in Control); eden zamenja drugega, in brskalnika ne potrebuje. Prinese tudi `safeerctl`, Safeer Link
iz ukazne vrstice (`safeerctl devices`, `safeerctl send datoteka --to NAPRAVA`, `--json` za skripte):
glej [docs/SAFEERCTL.md](docs/SAFEERCTL.md). S telefonom s Safeer OS Mobile lahko internet tega računalnika
ob izpadu domače povezave teče skozi telefon — brez dostopne točke: glej
[docs/INTERNET-GATEWAY.md](docs/INTERNET-GATEWAY.md).

**Nazaj na Cinnamon.** Nastavitve Safeer OS → *Nazaj na Cinnamon* (ali `safeer-os --nazaj-na-cinnamon` v terminalu,
tudi kadar namizje ne dela): Safeer OS se ne zažene več ob prijavi, Mintov pult, dock in videz se vrnejo, kot so bili
pred Safeer OS. Nič se ne odstrani, tvoji podatki ostanejo; nazaj prideš, ko Safeer OS odpreš iz menija.

## Zahteve

`.deb` in AppImage: Linux Mint 22 ali novejši, Ubuntu 24.04 ali novejši ali Debian 13, z GTK4 in
WebKitGTK 6.0 (AppImage je grajen proti glibc 2.39). Starejši sistemi, npr. Linux Mint 21: uporabi
Flatpak — GTK4 in naš WebKit prinese s sabo.

Iz izvorne kode `bash install.sh` za trenutnega uporabnika namesti isti brskalnik GTK4
(`safeer_brskalnik.py`) in preveri iste pakete kot `.deb`; `bash uninstall.sh` ga odstrani
(`--purge` tudi profil).

## Gradnja iz izvorne kode

```bash
bash build_deb.sh                  # paket Debian
bash packaging/build_appimage.sh   # AppImage
bash packaging/build_flatpak.sh    # Flatpak
```

Testi (en proces, samo GTK 4; podrobnosti v [CONTRIBUTING.sl.md](CONTRIBUTING.sl.md#preizkusi)):

```bash
PYTHONPATH=tests xvfb-run -a python3 -m pytest -q tests/
```

## Vzemi in predelaj

Kdor obvladuje brskalnik, določa pravila spleta. Projekt je pod AGPL-3.0 prav zato, da ga
lahko vzameš, zamenjaš sezname, spremeniš videz, dodaš, kar potrebuješ, in izdaš svojega.

## Sodelovanje

Glej [CONTRIBUTING.sl.md](CONTRIBUTING.sl.md). Varnostne težave gredo po poti iz
[SECURITY.md](SECURITY.md), zasebno in ne v javno prijavo.

## Licenca

GNU AGPL-3.0 — glej [LICENSE](LICENSE). Zaprta ali plačljiva raba: [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md). Vgrajeni katalog TMDB je samo za nekomercialno rabo.
