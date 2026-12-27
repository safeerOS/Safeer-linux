"""Gledalec prostora v Safeer Controlu (Prostori, krog 2): vidna pot ven iz celozaslonskega prikaza in besedila vrstice.

Zaslon naprave iz Prostorov se odpre CELOZASLONSKO (lastnik: »kot da si na tisti napravi«). Ker gredo tipke napravi, mora
biti izhod viden in zanesljiv: vrstica na vrhu (pokaze se ob odprtju in ko kazalec pride na zgornji rob) z gumboma
»Izhod iz celega zaslona« in »Zapri«, in DRZAN Esc (kratek Esc gre napravi - na telefonu je to Nazaj, na racunalniku Esc).
Super+Tab in Super+Alt+levo/desno iz gledalca vrneta v preklopnik Prostori (ce Control tece v Safeer OS).

Ta modul je brez GTK (stanje tipke z zunanjo uro, besedila); okno je v safeer_control.py (_VrsticaGledalca).
"""
from __future__ import annotations

from typing import Optional

#: Toliko casa (s) mora biti Esc drzan, da zapusti cel zaslon. Krajse = tipka gre napravi.
DRZI_ESC_S = 0.8
#: Toliko casa (s) ostane vrstica vidna po odprtju ali po tem, ko kazalec zapusti zgornji rob.
VRSTICA_VIDNA_S = 3.0
#: Zgornji rob (px), ki pokaze vrstico v celozaslonskem nacinu.
ROB_PX = 6
#: Najvec znakov, ki jih »Prilepi besedilo« natipka na napravi (vnos gre znak po znak).
NAJVEC_BESEDILA = 4000
#: Zaslon racunalnika: besedilo gre po kosih, kolikor ga gostitelj vzame v enem dogodku (core/link_vnos.NAJVEC_BESEDILA).
NAJVEC_KOS = 200
#: Gostitelj tipka z 12 ms na znak; naslednji kos posljemo sele, ko je prejsnji natipkan (tako ga je mogoce preklicati).
ZNAK_S = 0.013
#: Najvec datotek naenkrat, spuscenih v gledalec.
NAJVEC_DATOTEK = 20


class DrzanaTipka:
    """Esc v celozaslonskem gledalcu: kratek pritisk -> "kratko" (poslji napravi), drzan -> izhod iz celega zaslona.

    `pritisk` ob vsakem key-pressed (samodejno ponavljanje se ne steje), `poteklo` iz casovnika (True enkrat, ko je
    tipka drzana dovolj dolgo), `spust` ob key-released: "kratko", "izhod" (dolgo, a casovnik se ni sprozil),
    "nic" (izhod je ze bil) ali "" (tipka ni bila pritisnjena v tem gledalcu)."""

    def __init__(self, drzi_s: float = DRZI_ESC_S) -> None:
        self.drzi_s = drzi_s
        self._od: Optional[float] = None
        self._porabljeno = False

    @property
    def drzana(self) -> bool:
        return self._od is not None

    def pritisk(self, t: float) -> None:
        if self._od is None:
            self._od = t
            self._porabljeno = False

    def poteklo(self, t: float) -> bool:
        if self._od is not None and not self._porabljeno and t - self._od >= self.drzi_s:
            self._porabljeno = True
            return True
        return False

    def spust(self, t: float) -> str:
        if self._od is None:
            return ""
        od, porabljeno = self._od, self._porabljeno
        self._od, self._porabljeno = None, False
        if porabljeno:
            return "nic"
        return "izhod" if t - od >= self.drzi_s else "kratko"

    def ponastavi(self) -> None:
        self._od, self._porabljeno = None, False


def kosi_besedila(besedilo: str, najvec: int = NAJVEC_KOS) -> list:
    """Besedilo iz odlozisca v kose za vnos. Prelomi vrstic in tabulatorji postanejo presledek: gostitelj krmilnih
    znakov ne sprejme (cel kos bi tiho padel), Enter pa bi v terminalu ali klepetu sam kaj sprozil."""
    cisto = str(besedilo or "").replace("\r\n", "\n")
    cisto = "".join(z if ord(z) >= 32 else " " for z in cisto)[:NAJVEC_BESEDILA]
    return [cisto[i:i + najvec] for i in range(0, len(cisto), najvec)]


def poti_spuscenih(poti) -> list:
    """Spuscene datoteke za posiljanje: samo absolutne lokalne poti, brez podvojenih, najvec NAJVEC_DATOTEK."""
    izhod = []
    for p in poti or []:
        p = str(p or "")
        if p.startswith("/") and "\x00" not in p and p not in izhod:
            izhod.append(p)
        if len(izhod) >= NAJVEC_DATOTEK:
            break
    return izhod


BESEDILA = {
    "sl": {"preklici": "Prekliči lepljenje",
           "lepim": "Lepim besedilo … {n} %",
           "preklicano": "Lepljenje je preklicano.",
           "obnova": "Povezava je prekinjena, povezujem znova …",
           "zvok": "Zvok",
           "kakovost": "Kakovost slike",
           "k_najvisja": "Najvišja",
           "k_visoka": "Visoka",
           "k_srednja": "Srednja",
           "k_nizka": "Nizka",
           "monitor": "Monitor",
           "lina": "Linin zaslon", "lina_namig": "Pokaže zaslon, na katerem dela Lina (samo ogled)",
           "celo": "Celozaslonsko", "izhod": "Izhod iz celega zaslona", "namig": "Drži Esc za izhod iz celega zaslona",
           "prilepi": "Prilepi besedilo", "prilepi_namig": "Na napravi napiše besedilo iz odložišča tega računalnika",
           "zapri": "Zapri", "prazno": "Odložišče tega računalnika nima besedila.", "prilepljeno": "Besedilo je poslano napravi.",
           "posiljam": "Pošiljam datoteke ({n}) …", "poslano": "Datoteke so poslane ({n}).",
           "kakovost_nizja": "Ta naprava slike ne dohaja, zato je kakovost nižja.",
           "ni_poslano": "Datotek ni bilo mogoče poslati.", "prostori": "Zasloni (Super+Tab)"},
    "en": {"preklici": "Cancel pasting",
           "lepim": "Pasting text … {n} %",
           "preklicano": "Pasting was cancelled.",
           "obnova": "The connection dropped, reconnecting …",
           "zvok": "Sound",
           "kakovost": "Picture quality",
           "k_najvisja": "Best",
           "k_visoka": "High",
           "k_srednja": "Medium",
           "k_nizka": "Low",
           "monitor": "Monitor",
           "lina": "Lina’s screen", "lina_namig": "Shows the screen Lina works on (view only)",
           "celo": "Full screen", "izhod": "Leave full screen", "namig": "Hold Esc to leave full screen",
           "prilepi": "Paste text", "prilepi_namig": "Types the text from this computer’s clipboard on the device",
           "zapri": "Close", "prazno": "This computer’s clipboard has no text.", "prilepljeno": "The text was sent to the device.",
           "posiljam": "Sending files ({n}) …", "poslano": "Files sent ({n}).",
           "kakovost_nizja": "This device cannot keep up, so the quality is lower.",
           "ni_poslano": "The files could not be sent.", "prostori": "Screens (Super+Tab)"},
    "de": {"preklici": "Einfügen abbrechen",
           "lepim": "Text wird eingefügt … {n} %",
           "preklicano": "Das Einfügen wurde abgebrochen.",
           "obnova": "Verbindung unterbrochen, neuer Versuch …",
           "zvok": "Ton",
           "kakovost": "Bildqualität",
           "k_najvisja": "Beste",
           "k_visoka": "Hoch",
           "k_srednja": "Mittel",
           "k_nizka": "Niedrig",
           "monitor": "Monitor",
           "lina": "Linas Bildschirm", "lina_namig": "Zeigt den Bildschirm, auf dem Lina arbeitet (nur ansehen)",
           "celo": "Vollbild", "izhod": "Vollbild verlassen", "namig": "Esc gedrückt halten, um das Vollbild zu verlassen",
           "prilepi": "Text einfügen", "prilepi_namig": "Tippt den Text aus der Zwischenablage dieses Computers auf dem Gerät",
           "zapri": "Schließen", "prazno": "Die Zwischenablage dieses Computers enthält keinen Text.",
           "prilepljeno": "Der Text wurde an das Gerät gesendet.", "posiljam": "Dateien werden gesendet ({n}) …",
           "poslano": "Dateien gesendet ({n}).", "kakovost_nizja": "Dieses Gerät kommt nicht nach, daher ist die Qualität niedriger.",
           "ni_poslano": "Die Dateien konnten nicht gesendet werden.",
           "prostori": "Bildschirme (Super+Tab)"},
    "es": {"preklici": "Cancelar el pegado",
           "lepim": "Pegando texto … {n} %",
           "preklicano": "Se ha cancelado el pegado.",
           "obnova": "Se ha cortado la conexión, reconectando …",
           "zvok": "Sonido",
           "kakovost": "Calidad de imagen",
           "k_najvisja": "Máxima",
           "k_visoka": "Alta",
           "k_srednja": "Media",
           "k_nizka": "Baja",
           "monitor": "Monitor",
           "lina": "Pantalla de Lina", "lina_namig": "Muestra la pantalla en la que trabaja Lina (solo ver)",
           "celo": "Pantalla completa", "izhod": "Salir de pantalla completa",
           "namig": "Mantén Esc pulsado para salir de pantalla completa", "prilepi": "Pegar texto",
           "prilepi_namig": "Escribe en el dispositivo el texto del portapapeles de este ordenador", "zapri": "Cerrar",
           "prazno": "El portapapeles de este ordenador no tiene texto.", "prilepljeno": "El texto se ha enviado al dispositivo.",
           "posiljam": "Enviando archivos ({n}) …", "poslano": "Archivos enviados ({n}).",
           "kakovost_nizja": "Este dispositivo no da abasto; se ha bajado la calidad.",
           "ni_poslano": "No se pudieron enviar los archivos.", "prostori": "Pantallas (Super+Tab)"},
    "fr": {"preklici": "Annuler le collage",
           "lepim": "Collage du texte … {n} %",
           "preklicano": "Le collage a été annulé.",
           "obnova": "Connexion interrompue, reconnexion …",
           "zvok": "Son",
           "kakovost": "Qualité d’image",
           "k_najvisja": "Maximale",
           "k_visoka": "Élevée",
           "k_srednja": "Moyenne",
           "k_nizka": "Faible",
           "monitor": "Écran",
           "lina": "Écran de Lina", "lina_namig": "Affiche l’écran sur lequel Lina travaille (lecture seule)",
           "celo": "Plein écran", "izhod": "Quitter le plein écran", "namig": "Maintiens Échap pour quitter le plein écran",
           "prilepi": "Coller le texte", "prilepi_namig": "Tape sur l’appareil le texte du presse-papiers de cet ordinateur",
           "zapri": "Fermer", "prazno": "Le presse-papiers de cet ordinateur ne contient pas de texte.",
           "prilepljeno": "Le texte a été envoyé à l’appareil.", "posiljam": "Envoi des fichiers ({n}) …",
           "poslano": "Fichiers envoyés ({n}).", "kakovost_nizja": "Cet appareil ne suit pas ; la qualité a été réduite.",
           "ni_poslano": "Les fichiers n’ont pas pu être envoyés.",
           "prostori": "Écrans (Super+Tab)"},
    "it": {"preklici": "Annulla incolla",
           "lepim": "Incollo il testo … {n} %",
           "preklicano": "L’incolla è stato annullato.",
           "obnova": "Connessione interrotta, mi ricollego …",
           "zvok": "Audio",
           "kakovost": "Qualità immagine",
           "k_najvisja": "Massima",
           "k_visoka": "Alta",
           "k_srednja": "Media",
           "k_nizka": "Bassa",
           "monitor": "Monitor",
           "lina": "Schermo di Lina", "lina_namig": "Mostra lo schermo su cui lavora Lina (sola visione)",
           "celo": "Schermo intero", "izhod": "Esci dallo schermo intero", "namig": "Tieni premuto Esc per uscire dallo schermo intero",
           "prilepi": "Incolla testo", "prilepi_namig": "Scrive sul dispositivo il testo degli appunti di questo computer",
           "zapri": "Chiudi", "prazno": "Gli appunti di questo computer non contengono testo.",
           "prilepljeno": "Il testo è stato inviato al dispositivo.", "posiljam": "Invio dei file ({n}) …",
           "poslano": "File inviati ({n}).", "kakovost_nizja": "Questo dispositivo non tiene il passo: qualità ridotta.",
           "ni_poslano": "Non è stato possibile inviare i file.",
           "prostori": "Schermi (Super+Tab)"},
}


def besedilo(jezik: Optional[str], kljuc: str, **vrednosti) -> str:
    b = BESEDILA.get(str(jezik or "en")[:2], BESEDILA["en"]).get(kljuc) or BESEDILA["en"][kljuc]
    for k, v in vrednosti.items():
        b = b.replace("{" + k + "}", str(v))
    return b
