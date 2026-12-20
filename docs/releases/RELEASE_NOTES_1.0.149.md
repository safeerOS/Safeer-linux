# Safeer Browser 1.0.149 · Safeer OS 0.4.110 · Safeer Control 2.1.103

## Slovenščina
- **Datoteke, drugi disk:** disk, ki ga Linux ni priklopil sam, se pokaže v stranski vrstici med napravami; klik ga priklopi in odpre. Če je Windows disk pustil v stanju »hitrega zagona«, Safeer to pove in svetuje popoln izklop Windows.
- **Kopiraj na / Premakni na:** v meniju datotek ali map (tudi pri več izbranih) en korak do drugega diska ali domače mape; datoteka pristane v zadnji mapi, ki si jo odprl na tistem disku, sicer v njegovem korenu. Obstoječih datotek se ne prepiše, ob kopiranju je na voljo Razveljavi; obvestilo z gumbom ostane vidno vsaj 12 s, pred »Premakni na« je ločnica.
- **NTFS samo za branje:** NTFS disk, ki ga priklopiš s klikom, se priklopi samo za branje, zato ni cilj kopiranja ali premika; pisanje omogoča le vnos v /etc/fstab. Diski brez pravice pisanja se v tem meniju ne ponudijo.

## English
- **Files, second drive:** a drive Linux has not mounted shows in the side list under devices; a click mounts and opens it. If Windows left the drive in a fast-startup state, Safeer says so and advises a full Windows shutdown.
- **Copy to / Move to:** in the context menu of files or folders (also for several selected), one step to another drive or the home folder; the item lands in the last folder you opened on that drive, otherwise in its root. Existing files are never overwritten, and Undo is offered; the notice with a button stays at least 12 s, and a separator precedes Move to.
- **NTFS read-only:** an NTFS drive mounted by a click is mounted read-only, so it is not a copy or move target; only an /etc/fstab entry makes it writable. Drives without write permission are not offered in this menu.
