// Namizje Safeer OS za Windows in Linux (Qt Quick). Ista dela kot na Linuxu: iskanje, Medijski center, datoteke, programi,
// Safeer Link. Podatki pridejo iz Pythona prek »Most« (iste metode kot spletna stran na Linuxu).
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Shapes
import "../izhod.js" as Izhod
import "../besedila-namizja.js" as Besedila
import "../iskanje.js" as Iskanje

Item {
    id: koren
    width: 1440; height: 860

    // ------------------------------------------------------------------ most in besedila
    property var cakajo: ({})
    function klic(metoda, argumenti, ok, napaka) {
        var id = Most.klic(metoda, JSON.stringify(argumenti || []))
        cakajo[id] = { ok: ok, napaka: napaka }
    }
    Connections {
        target: Most
        function onOdgovor(id, uspeh, podatki) {
            var c = koren.cakajo[id]; if (!c) return
            delete koren.cakajo[id]
            var v = null
            try { v = JSON.parse(podatki) } catch (e) {}
            if (uspeh && c.ok) c.ok(v)
            else if (!uspeh && c.napaka) c.napaka(v)
        }
        function onDogodek(vrsta, podatki) {
            var p = null
            try { p = JSON.parse(podatki) } catch (e) {}
            if (vrsta === "datoteke" && p && p.pot && p.pot === datoteke.pogledVira()) datoteke.nalozi(true)
            if (vrsta === "nosilci") datoteke.osveziNosilce()
            if (vrsta === "govor" && p) govor.dogodek(p)
            if (vrsta === "videz" && p) koren.uporabiVidez(p)
            if (vrsta === "jezik" && p && p.jezik) koren.nastaviJezik(p.jezik)   // izbira v vodniku ob prvem zagonu
            if (vrsta === "iskanjeOdDrugod" && p && p.q) { polje.text = p.q; polje.forceActiveFocus() }
            if (vrsta === "predvajalnik" && p) koren.prejmiMedij(++koren.medijKlic, p)
            if (vrsta === "medijskaKnjiznica") koren.osveziMedij()
            if (vrsta === "prostori") zasloniPlosca.preklopi()   // tudi bližnjica, vendar niso odvisni od nje
            if (vrsta === "prilagodi") prilagodi.odpri()   // Nastavitve Safeer OS -> Namizje -> Prilagodi namizje
            if (vrsta === "programi") programi.osveziTiho()   // program namescen ali odstranjen
            if (vrsta === "priljubljeno" && p) koren.nastaviPriljubljeno(p)   // tudi sprememba na delovni povrsini WebKit
            if (vrsta === "pokaziNaNamizju" && p) koren.pokaziNaNamizju(p)
            if (vrsta === "sporocilaStevilo" && p) { koren.sporocilNeprebranih = Math.max(0, Number(p.n) || 0); zadetki.sporocilaCas = 0 }
            // Tiha preverba posodobitev (safeer_os._posodobitve_tiho): opomba pod iskanjem, kot na Domov aplikacije.
            if (vrsta === "posodobitev" && p) koren.posodobitev = (p.nove || []).length ? String(p.opis || "") : ""
            // Safeer Agent nastavljen ali izklopljen v Nastavitvah: lupa pokaze ali skrije vnos agenta.
            if (vrsta === "agent" && p) koren.agentNaVoljo = !!p.na_voljo
        }
    }
    property string jezik: "sl"
    // Barve iz assets/os/tokens.css (en vir z vmesnikom, Spletom, delovno povrsino in Controlom): paleto poslje
    // core/os_lupina.paleta ob »zacetek« in dogodku »videz«. Spodaj je le rezerva do prvega odgovora (iste vrednosti,
    // preverja tests/test_namizje_celota.py), da prvi izris ni v drugih barvah.
    property var paleta: ({ poudarek: "#8ac7ff", poudarekTemna: "#0b1424", besedilo: "#eaf2ff", medlo: "#afbed4",
                            tise: "#93a9c4", vnos: "#121d2d", ozadje: "#0b1424", ozadje2: "#152a3d", fokus: "#9dceff",
                            opozorilo: "#ffcf8a", rdeca: "#ff6b6b",
                            karticaRgb: [0.0627, 0.102, 0.1686], poudarekRgb: [0.5412, 0.7804, 1], prekrivRgb: [1, 1, 1],
                            robRgb: [0.8275, 0.898, 1], robA: 0.23, vrste: ({}), kontrast: false, merilo: 1 })
    property real zameglitev: 1.0
    property real prosojnost: 0.55
    // Kontrast (tema sistema »Kontrast«): plosce skoraj neprosojne in brez zameglitve, robovi mocnejsi - kot
    // »Manj prosojnosti« na delovni povrsini WebKit.
    readonly property bool kontrast: !!paleta.kontrast
    readonly property real prosojnostPlosc: kontrast ? Math.max(0.94, prosojnost) : prosojnost
    readonly property real zameglitevPlosc: kontrast ? 0 : zameglitev
    // Velikost besedila sistema (Cinnamon); QML pise v pikslih, zato jih pomnozimo sami.
    readonly property real merilo: Math.max(1, Math.min(2, Number(paleta.merilo) || 1))
    function px(n) { return Math.round(n * merilo) }
    property var videz: ({})
    // Zmanjsano gibanje: animacije sistema izklopljene (GNOME Dostopnost, gtk-enable-animations) - brez prehodov, povecav
    // in vstopa panelov (AGENTS.md, dostopnost). Zacetna vrednost pride iz Pythona pred nalaganjem (Gibanje), da ze prvi
    // izris ne animira; sprememba med delom pride z dogodkom »videz«.
    property bool gibanje: typeof Gibanje === "undefined" ? true : !!Gibanje
    function plosca(a) { var c = paleta.karticaRgb; return Qt.rgba(c[0], c[1], c[2], a) }
    function poudarekA(a) { var c = paleta.poudarekRgb; return Qt.rgba(c[0], c[1], c[2], a) }
    function prekriv(a) { var c = paleta.prekrivRgb || [1, 1, 1]; return Qt.rgba(c[0], c[1], c[2], a) }
    function crta(a) { var c = paleta.robRgb || [1, 1, 1]; return Qt.rgba(c[0], c[1], c[2], kontrast ? Math.max(0.45, a * 2.5) : a) }
    function barvaVrste(v) { var b = paleta.vrste || {}; return b[v] || b.program || paleta.tise }
    function uporabiVidez(v) {
        if (!v) return
        // Dogodek »videz« lahko prinese samo del (npr. le kontrast in velikost besedila): ostalo ostane.
        var z = {}
        for (var k in koren.videz) z[k] = koren.videz[k]
        for (var k2 in v) z[k2] = v[k2]
        koren.videz = z
        if (v.paleta) koren.paleta = v.paleta
        if (v.ozadje !== undefined) koren.ozadjeUrl = v.ozadje || ""
        if (v.zameglitev !== undefined) koren.zameglitev = v.zameglitev
        if (v.prosojnost !== undefined) koren.prosojnost = v.prosojnost
        if (v.gibanje !== undefined) {
            koren.gibanje = !!v.gibanje
            if (!koren.gibanje && vstop.running) vstop.complete()
        }
    }
    // Besedila: assets/os/besedila-namizja.js - isti slovar kot delovna povrsina WebKit (sl, en, de, es, fr, it).
    readonly property var besedila: Besedila.BESEDILA_NAMIZJA
    function nastaviJezik(j) { koren.jezik = besedila[j] ? j : "en" }
    // Windows: Koš namesto Smeti in »Ta PC« (kljuci win_…); namizje QML ima pri nekaterih sporocilih manj zamenjav (qml_…).
    property string platforma: "windows"
    property bool dockNaVoljo: true
    function t(k, vr) {
        var d = besedila[jezik] || besedila.en, en = besedila.en
        var s = (platforma === "windows" && (d["win_" + k] || en["win_" + k])) || d["qml_" + k] || d[k] || en["qml_" + k] || en[k] || k
        if (vr) for (var x in vr) s = s.split("{" + x + "}").join(vr[x])
        return s
    }
    function velikost(b) {
        if (!b) return ""
        var e = ["B", "KB", "MB", "GB", "TB"], i = 0
        while (b >= 1024 && i < 4) { b /= 1024; i++ }
        var st = i ? b.toFixed(b < 10 ? 1 : 0) : String(b)
        return (jezik === "en" ? st : st.replace(".", ",")) + " " + e[i]     // decimalna vejica kot delovna.js
    }
    function cas(s) {
        if (!s) return ""
        var d = new Date(s * 1000), z = new Date()
        if (d.toDateString() === z.toDateString()) return Qt.formatTime(d, "hh:mm")
        if (jezik === "sl") return Qt.formatDate(d, "d. M. yyyy")
        // Drugi jeziki: kratek datum po krajevnih navadah (isti jeziki kot LOKALE v delovna.js).
        var l = ({ en: "en_GB", de: "de_DE", es: "es_ES", fr: "fr_FR", it: "it_IT" })[jezik] || "en_GB"
        return d.toLocaleDateString(Qt.locale(l), Locale.ShortFormat)
    }
    function obvesti(besedilo, dejanje, ob) { obvestilo.pokazi(besedilo, dejanje, ob) }
    // Linux: trajni izbris potrdi sistemsko okno Safeer OS. »Izpraznjeno« recemo samo, ce ni ostalo nic.
    function izprazniSmeti(potem) {
        koren.klic("izprazniSmeti", [], function (r) {
            if (r && r.potrjeno) koren.obvesti(r.ostalo ? koren.t("smetiOstalo", { n: r.ostalo, velikost: r.ostaloBajtov ? " (" + koren.velikost(r.ostaloBajtov) + ")" : "" })
                                                        : koren.t("smetiIzpraznjene"))
            potem()
        }, function () { potem(); koren.obvesti(koren.t("niUspelo")) })
    }
    // Stavek za Safeer Agenta (core/agent/storitev.vprasaj_tukaj): izid pove obvestilo - brez modela to tudi pove.
    function vprasajAgenta(q) {
        obvesti(t("agentDela"))
        klic("agentVprasaj", [q], function (r) {
            // Model ni odgovoril: vnos agenta takoj skrijemo (prazen gumb ni dovoljen, AGENTS.md).
            if (r && (r.koda === "ni_modela" || r.koda === "model_ni_dosegljiv")) koren.agentNaVoljo = false
            if (r && r.koda === "ni_modela") obvesti(t("agentNiNastavljen"))
            else if (r && r.koda === "model_ni_dosegljiv") obvesti(t("agentNedosegljiv"))
            else obvesti((r && r.povzetek) || t("niUspelo"))
        }, function () { obvesti(t("niUspelo")) })
    }
    // Ukaz Lini (core/lina_povezava.py, pogodba v1; isto kot povejLini v delovna.js): samo iz vrstice »Povej Lini«.
    property bool linaTece: false
    function povejLini(q, glas) {
        if (linaTece) { obvesti(t("linaZasedena")); return }      // Lina odgovarja do 130 s: brez dvojnega dejanja
        obvesti(t("linaPosiljam"))
        linaTece = true
        klic("linaPoslji", [q, glas ? "glas" : "tipkovnica"], function (r) {
            linaTece = false
            r = r || {}
            if (r.koda === "caka_potrditev") obvesti(t("linaPotrdi"))
            else if (r.koda === "ni_line") obvesti(t("linaNi"))
            else if (r.koda === "prevelik") obvesti(t("linaPrevelik"))
            else if (r.ok) obvesti(r.besedilo || t("linaOk"))
            else if (r.koda === "zasedeno") obvesti(t("linaZasedena"))
            else if (r.koda === "cas" || r.koda === "napaka") obvesti(r.besedilo || t("linaBrezOdgovora"))   // morda je izveden
            else obvesti(r.besedilo || t("linaNapaka"))
        }, function () { linaTece = false; obvesti(t("linaBrezOdgovora")) })
    }
    // Vnos agenta samo, ce model res odgovarja (safeer_os agentLupa: preverba v ozadju z rokom 1,5 s, izid velja 60 s).
    // Ob vsakem odprtju lupe, uporabnik ne caka (lastnik, 5. 11. 2026: naslov nastavljen, model ne tece -> prazen vnos).
    function osveziAgenta() {
        klic("agentLupa", [], function (r) { koren.agentNaVoljo = !!(r && r.na_voljo) }, function () {})
    }
    onLupaOdprtaChanged: if (lupaOdprta) osveziAgenta()
    // Razdelek Datoteke ali Programi z drugega mesta (okno Zapiski, Nastavitve …): plosca na namizju dobi fokus, Datoteke
    // pri mapi. Prej se je odprlo staro glavno okno Safeer OS (popis 3.1, safeer_os._pokazi_na_namizju, 18. 10. 2026).
    function pokaziNaNamizju(p) {
        if (p.razdelek === "datoteke") { if (p.pot) datoteke.odpriLokalno(p.pot); datoteke.fokus() }
        else if (p.razdelek === "programi") programi.fokus()
    }
    // »{n} naprav«: slovenscina ima ednino, dvojino in mnozino (isto pravilo kot delovna.js).
    function steviloNaprav(n) {
        var m = n % 100
        if (jezik !== "sl") return t(n === 1 ? "naprav1" : "napravN", { n: n })
        return m === 1 ? t("naprav1") : m === 2 ? t("naprav2") : (m === 3 || m === 4) ? t("naprav34", { n: n }) : t("napravN", { n: n })
    }

    // ------------------------------------------------------------------ ozadje
    property string ozadjeUrl: ""
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: koren.paleta.ozadje }
            GradientStop { position: 1; color: koren.paleta.ozadje2 }
        }
    }
    Image {
        id: ozadje
        anchors.fill: parent
        source: koren.ozadjeUrl
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: false
        sourceSize.width: 1920
        opacity: status === Image.Ready ? 1 : 0
        Behavior on opacity { enabled: koren.gibanje; NumberAnimation { duration: 600 } }
    }
    MultiEffect {
        id: zamegljeno
        anchors.fill: ozadje
        source: ozadje
        blurEnabled: true
        blur: koren.zameglitevPlosc
        Behavior on blur { enabled: koren.gibanje; NumberAnimation { duration: 200 } }
        blurMax: 64
        saturation: 0.15
        brightness: -0.08
        // Vidna mora biti (sicer se ne izrise v teksturo); skrijejo jo panelni ShaderEffectSource (hideSource).
    }

    // ------------------------------------------------------------------ iskanje (zgoraj na sredini)
    // Ista lupa kot na delovni povrsini WebKit (delovna.js isci, pregled enakosti 15. 10. 2026): splet, programi in
    // nastavitve sistema, Safeer OS, naprave v Linku, datoteke, zapiski, mediji (knjiznica, katalog iz predpomnilnika,
    // »Poisci v Medijskem centru«) in »Prikazi na …« (npr. »film na tv«). Iskanje z glasom (core/os_govor.py) na tem
    // racunalniku. Enter odpre oznaceno (program pred spletom, nauceno najprej), Shift+Enter vedno splet.
    // Lupa izven poti (lastnik, 19. 10. 2026: »stranska vrstica in iskalna lupa morata ostati izven poti, a preprosto
    // dosegljivi«; v lupi je tudi Safeer Agent): zlozena je kratko polje z namigom Ctrl+K, cipi (Safeer Link, Sporocila)
    // so v isti vrstici, paneli zato zacnejo visje. Klik, Ctrl+K ali tipkanje kjerkoli na namizju (kot Rofi) jo razsiri;
    // sredina ostane na istem mestu (brez skoka panelov in gumba Nastavitve). Izbira »razsirjena« (Nastavitve -> Namizje)
    // vrne prejsnjo postavitev. Samo Linux: na Windows ta QML ni preizkusen (izven obsega te spremembe).
    property bool agentNaVoljo: false
    readonly property bool lupaZlozljiva: platforma === "linux" && (priljubljeno.nastavitve || {}).lupa !== "razsirjena"
    readonly property bool lupaOdprta: !lupaZlozljiva || polje.activeFocus || polje.text !== "" || govor.plosca !== "" || govor.poslusa()
    readonly property real sredinaLupe: robZgoraj + 18 + 27
    readonly property real sirinaLupe: Math.min(640, koren.width * 0.46)
    readonly property real sirinaZlozene: Math.min(sirinaLupe, px(300))
    Steklo {
        id: iskanje
        objectName: "iskanje"
        zamegljeno: zamegljeno
        z: koren.lupaZlozljiva && koren.lupaOdprta ? 12 : 0
        width: koren.lupaOdprta ? koren.sirinaLupe : koren.sirinaZlozene
        height: koren.lupaOdprta ? 54 : 44
        // Zlozena: lupa in cipi skupaj na sredini; razsirjena: lupa na sredini (cipi se umaknejo).
        x: koren.lupaOdprta ? (koren.width - width) / 2 : (koren.width - width - (vrsticaCipov.width > 0 ? vrsticaCipov.width + 12 : 0)) / 2
        y: koren.sredinaLupe - height / 2
        polmer: height / 2
        Behavior on width { enabled: koren.gibanje; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
        Behavior on height { enabled: koren.gibanje; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
        Behavior on x { enabled: koren.gibanje; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
        TextField {
            id: polje
            objectName: "iskalnoPolje"
            anchors.fill: parent; anchors.leftMargin: 52; anchors.rightMargin: (mikrofon.visible ? 56 : 18) + (namigLupe.visible ? namigLupe.width + 8 : 0)
            placeholderText: govor.stanje === "poslusam" ? koren.t("govorPoslusam") : govor.stanje === "prepoznavam" ? koren.t("govorPrepoznavam")
                           : !koren.lupaOdprta ? koren.t(koren.agentNaVoljo ? "lupaKratkoAgent" : "lupaKratko")
                           : koren.t(koren.agentNaVoljo ? "isciAliUkazi" : "isci")
            placeholderTextColor: koren.paleta.medlo
            color: koren.paleta.besedilo; font.pixelSize: koren.px(koren.lupaOdprta ? 16 : 15)
            background: Item {}
            Accessible.name: koren.t(koren.agentNaVoljo ? "isciAliUkazi" : "isci")
            Accessible.description: "Ctrl+K"
            onTextChanged: casovnikIskanja.restart()
            onActiveFocusChanged: if (activeFocus) koren.osveziAgenta()
            Keys.onReturnPressed: function (d) { potrdiNiz(d) }
            Keys.onEnterPressed: function (d) { potrdiNiz(d) }
            function potrdiNiz(d) {
                if (d.modifiers & Qt.ShiftModifier) { if (polje.text.trim()) zadetki.izberiVnos({ vrsta: "splet", kljuc: polje.text.trim() }) }
                // Ctrl+Enter: stavek gre Safeer Agentu (kot v oknu Safeer OS).
                else if ((d.modifiers & Qt.ControlModifier) && koren.agentNaVoljo) { if (polje.text.trim()) zadetki.izberiVnos({ vrsta: "agent", kljuc: polje.text.trim() }) }
                else zadetki.enter()
            }
            Keys.onDownPressed: { zadetki.premaknjen = true; zadetki.trenutni = Math.min(zadetki.trenutni + 1, zadetkiModel.count - 1) }
            Keys.onUpPressed: { zadetki.premaknjen = true; zadetki.trenutni = Math.max(zadetki.trenutni - 1, 0) }
            // Escape: najprej zapre, kar je odprto (besedilo, govor); prazna lupa se zlozi (fokus gre namizju).
            Keys.onEscapePressed: { if (!koren.zapriVrhnje()) koren.forceActiveFocus() }
        }
        Lupa { x: 20; anchors.verticalCenter: parent.verticalCenter }
        Text {
            textFormat: Text.PlainText
            id: namigLupe
            objectName: "namigLupe"
            visible: !koren.lupaOdprta
            text: "Ctrl+K"
            anchors.right: parent.right; anchors.rightMargin: mikrofon.visible ? 56 : 16; anchors.verticalCenter: parent.verticalCenter
            color: koren.paleta.tise; font.pixelSize: koren.px(11)
            Accessible.ignored: true
        }
        // Mikrofon: prvi pritisk ponudi prenos prepoznave (ce je se ni), sicer poslusa; med poslusanjem konca govor.
        GumbIkona {
            id: mikrofon
            objectName: "gumbMikrofon"
            visible: koren.platforma === "linux"
            anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
            width: 36; height: 36; velikostIkone: 19
            pot: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3z M5 11a7 7 0 0 0 14 0 M12 18v3"
            ime: koren.t("mikrofonNaslov")
            vklopljen: govor.poslusa()
            onKlik: govor.klik()
        }
    }
    Timer { id: casovnikIskanja; interval: 180; onTriggered: zadetki.isci(polje.text) }
    // Escape zapre, kar je zgoraj (kot Nazaj na daljincu TV): Prilagodi namizje, sicer zadetke iskanja. Meniji in okna
    // (Popup, Menu) se zaprejo sami (CloseOnEscape), zato bliznjica takrat ne velja. Puscice in Tab: vsak del namizja
    // (iskanje, Medijski center, viri in seznam Datotek, kategorije in mreza Programov, gumbi) ima fokus in tipke.
    function zapriVrhnje() {
        if (prilagodi.visible) { prilagodi.zapri(); return true }
        // Govor: Escape preklice poslusanje (kot na delovni povrsini) in zapre plosco govora.
        if (govor.plosca !== "" || govor.poslusa()) { if (govor.poslusa()) koren.klic("govorPreklici", []); govor.plosca = ""; return true }
        if (polje.text !== "") { polje.text = ""; polje.forceActiveFocus(); return true }
        return false
    }
    Shortcut {
        sequences: [StandardKey.Cancel, "Back"]
        // V lupi Escape obdela polje samo (Keys.onEscapePressed): prvi pocisti, drugi lupo zlozi - brez dvojnega klica.
        enabled: (prilagodi.visible || polje.text !== "" || govor.plosca !== "" || govor.poslusa()) && !izhodi.visible && !meniNamizja.visible
                 && !polje.activeFocus
        onActivated: koren.zapriVrhnje()
    }
    // Ctrl+K (kot na delovni povrsini): v iskanje od koderkoli na namizju.
    Shortcut { sequence: "Ctrl+K"; onActivated: { polje.forceActiveFocus(); polje.selectAll() } }
    // Tipkanje kjerkoli na namizju (kot Rofi, lastnik, 19. 10. 2026): natisljiv znak brez Ctrl/Alt/Meta, ki ga noben
    // gradnik ni porabil (polje za vnos, seznam Datotek ...), odpre lupo s tem znakom. Presledek ne (predogled v Datotekah).
    focus: true
    function tipkaZaLupo(d) {
        return !!d.text && d.text.length === 1 && d.text !== " " && d.text.charCodeAt(0) >= 32 && d.text.charCodeAt(0) !== 127
            && !(d.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
    }
    Keys.onPressed: function (d) {
        if (!koren.tipkaZaLupo(d) || prilagodi.visible) return
        polje.forceActiveFocus()
        polje.insert(polje.cursorPosition, d.text)
        d.accepted = true
    }

    // ------------------------------------------------------------------ iskanje z glasom (core/os_govor.py)
    // Kot delovna.js (mikrofonKlik, govorDogodek): prepoznava na tem racunalniku, nic ne gre na splet; prepoznano
    // besedilo gre v polje in se isce kot natipkano - nic se ne odpre samo od sebe.
    QtObject {
        id: govor
        objectName: "govor"
        property string stanje: ""       // "", "poslusam", "prepoznavam", "namescam"
        property string plosca: ""       // "", "ponudba", "prenos", "poslusam"
        property int mb: 0
        property int odstotek: 0
        property string delno: ""
        property var ravni: []
        function poslusa() { return stanje === "poslusam" || stanje === "prepoznavam" }
        function klik() {
            if (stanje === "poslusam") { koren.klic("govorUstavi", []); return }
            if (stanje === "prepoznavam" || stanje === "namescam") return
            koren.klic("govorStanje", [], function (s) {
                if (!s || !s.podprto) koren.obvesti(koren.t("govorNiPodprto"))
                else if (s.namescam) { govor.odstotek = 0; govor.plosca = "prenos"; govor.stanje = "namescam" }
                else if (!s.namesceno) { govor.mb = Math.max(1, Math.round((s.prenos || 0) / 1e6)); govor.plosca = "ponudba" }
                else govor.poslusaj()
            }, function () { koren.obvesti(koren.t("govorNiPodprto")) })
        }
        function poslusaj() {
            koren.klic("govorPoslusaj", [], function (ok) { if (!ok) koren.obvesti(koren.t("govorNapaka")) },
                       function () { koren.obvesti(koren.t("govorNapaka")) })
        }
        function namesti() {
            koren.klic("govorNamesti", [], function (ok) {
                if (ok) { govor.odstotek = 0; govor.plosca = "prenos"; govor.stanje = "namescam" }
                else { govor.plosca = ""; koren.obvesti(koren.t("govorNiPodprto")) }
            }, function () { govor.plosca = ""; koren.obvesti(koren.t("govorNiPodprto")) })
        }
        property string zadnjiGlas: ""       // Lini povemo, ali je bil ukaz izgovorjen
        function dogodek(d) {
            var v = d.vrsta
            if (v === "raven") { var r = ravni.slice(-33); r.push(d.r || 0); ravni = r; return }
            if (v === "delno") { if (poslusa()) delno = d.besedilo || ""; return }
            if (v === "poslusam") { ravni = []; delno = ""; plosca = "poslusam"; polje.text = ""; polje.forceActiveFocus() }
            else if (v === "prepoznavam") { plosca = "poslusam"; if (!delno) delno = koren.t("govorPrepoznavam") }
            else if (v !== "namescam" && plosca === "poslusam") plosca = ""
            stanje = (v === "poslusam" || v === "prepoznavam" || v === "namescam") ? v : ""
            if (v === "namescam") { odstotek = d.odstotek || 0; plosca = "prenos" }
            else if (v === "namesceno") { plosca = ""; poslusaj() }
            else if (v === "besedilo") {
                if (d.besedilo) { zadnjiGlas = d.besedilo.trim(); polje.text = d.besedilo; polje.forceActiveFocus(); casovnikIskanja.stop(); zadetki.isci(d.besedilo) }
                else koren.obvesti(koren.t("govorTisina"))
            }
            else if (v === "tisina") koren.obvesti(koren.t("govorTisina"))
            else if (v === "napaka") {
                plosca = ""
                if (d.razlog !== "preklicano") koren.obvesti(koren.t(d.razlog === "mikrofon" ? "govorMikrofon" : d.razlog === "prenos" ? "govorPrenosNapaka" : "govorNapaka"))
            }
        }
    }
    Steklo {
        id: govorPlosca
        objectName: "govorPlosca"
        zamegljeno: zamegljeno
        z: 11
        visible: govor.plosca !== ""
        width: iskanje.width; x: iskanje.x; y: iskanje.y + iskanje.height + 8
        height: govorVsebina.implicitHeight + 32
        // Skoraj neprosojno: zadetki lezijo cez plosce Datoteke in Programi, njihovo besedilo (opozorilo o prostoru,
        // kategorije) se je pri 0,82 videlo skozi (posnetek 1440 x 900, 15. 10. 2026).
        barva: koren.plosca(Math.max(0.96, koren.prosojnostPlosc))
        ColumnLayout {
            id: govorVsebina
            anchors.fill: parent; anchors.margins: 16; spacing: 10
            Text { textFormat: Text.PlainText; visible: govor.plosca === "ponudba"; text: koren.t("govorNamestiNaslov"); color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true }
            Text { textFormat: Text.PlainText; visible: govor.plosca === "ponudba"; text: koren.t("govorNamestiOpis", { mb: govor.mb }); Layout.fillWidth: true; wrapMode: Text.WordWrap
                   color: koren.paleta.medlo; font.pixelSize: koren.px(13) }
            Text { textFormat: Text.PlainText; visible: govor.plosca === "prenos"; text: koren.t("govorPrenasam", { o: govor.odstotek }); color: koren.paleta.besedilo; font.pixelSize: koren.px(13) }
            Rectangle {
                visible: govor.plosca === "prenos"; Layout.fillWidth: true; height: 6; radius: 3; color: koren.prekriv(0.12)
                Accessible.role: Accessible.ProgressBar; Accessible.name: govor.odstotek + " %"
                Rectangle { height: parent.height; radius: 3; color: koren.paleta.poudarek; width: parent.width * Math.min(1, govor.odstotek / 100) }
            }
            // Valovi glasnosti: tisina so pike, govor stolpci (kot govorValovi na delovni povrsini).
            RowLayout {
                visible: govor.plosca === "poslusam"; Layout.fillWidth: true; spacing: 10
                GumbIkona { pot: "M6 6l12 12 M18 6L6 18"; ime: koren.t("govorPreklici"); onKlik: koren.klic("govorPreklici", []) }
                Row {
                    Layout.fillWidth: true; spacing: 3; height: 26
                    Repeater {
                        model: 34
                        delegate: Rectangle {
                            required property int index
                            readonly property real r: govor.ravni[govor.ravni.length - 34 + index] || 0
                            width: 3; radius: 1.5; anchors.verticalCenter: parent.verticalCenter
                            height: r < 0.28 ? 3 : Math.round(3 + (r - 0.28) / 0.72 * 22)
                            color: govor.stanje === "prepoznavam" ? koren.paleta.medlo : koren.paleta.poudarek
                        }
                    }
                }
                GumbIkona { pot: "M7 7h10v10H7z"; polnilo: true; poudarjen: true; ime: koren.t("govorKoncaj"); onKlik: koren.klic("govorUstavi", []) }
            }
            Text { textFormat: Text.PlainText; visible: govor.plosca === "poslusam" && govor.delno !== ""; text: govor.delno; Layout.fillWidth: true; wrapMode: Text.WordWrap
                   color: koren.paleta.besedilo; font.pixelSize: koren.px(14) }
            RowLayout {
                visible: govor.plosca === "ponudba" || govor.plosca === "prenos"; Layout.alignment: Qt.AlignRight; spacing: 8
                Gumb { visible: govor.plosca === "ponudba"; besedilo: koren.t("govorNeZdaj"); onKlik: govor.plosca = "" }
                Gumb { id: gumbPrenesiGovor; objectName: "govorPrenesi"; visible: govor.plosca === "ponudba"; besedilo: koren.t("govorPrenesi"); poudarjen: true
                       onKlik: govor.namesti() }
                Gumb { visible: govor.plosca === "prenos"; besedilo: koren.t("govorPrekini"); onKlik: koren.klic("govorPrekliciNamestitev", []) }
            }
        }
        onVisibleChanged: if (visible && govor.plosca === "ponudba") gumbPrenesiGovor.forceActiveFocus()
    }

    ListModel { id: zadetkiModel; objectName: "zadetkiModel" }
    Steklo {
        id: zadetki
        objectName: "zadetki"
        zamegljeno: zamegljeno
        z: 10
        property int trenutni: 0
        property int zahteva: 0
        property int caka: 0
        property bool poEnter: false
        property var miska: null            // zadnje mesto kazalca nad zadetki; null, dokler se seznam ne pokaze in premakne
        onVisibleChanged: miska = null
        visible: polje.text.length > 0 && zadetkiModel.count > 0 && govor.plosca === ""
        width: iskanje.width; x: iskanje.x; y: iskanje.y + iskanje.height + 8
        height: Math.min(Math.max(80, koren.height - y - koren.robSpodaj - 40), seznamZadetkov.contentHeight + 16)
        // Skoraj neprosojno: zadetki lezijo cez plosce Datoteke in Programi, njihovo besedilo (opozorilo o prostoru,
        // kategorije) se je pri 0,82 videlo skozi (posnetek 1440 x 900, 15. 10. 2026).
        barva: koren.plosca(Math.max(0.96, koren.prosojnostPlosc))
        // Ucenje lupe (core/os_lupa.py, isti zapis kot prejsnja delovna povrsina): kar je uporabnik za tak niz ze
        // izbral, je oznaceno. Izbire [niz, kljuc, cas, prvi]; novejse stejejo vec (polovica po 30 dneh), enak niz dvojno.
        property var izbire: []
        property string zadnjiNiz: ""
        property bool premaknjen: false
        property var cilj: null             // »Prikazi na …«: {q, vrste} ali null
        property var napraveCilja: []
        property string privzetiKljuc: ""
        onTrenutniChanged: if (trenutni >= 0 && trenutni < zadetkiModel.count) seznamZadetkov.positionViewAtIndex(trenutni, ListView.Contain)
        function nizUcenja(q) { return Iskanje.SafeerIskanje.brezNaglasa(q).replace(/\s+/g, " ").trim() }
        function kljucZadetka(z) {
            if (z.vrsta === "lina") return ""          // se ne uci in nikoli ni privzeta: ukaz gre Lini le po izrecni izbiri
            if (z.vrsta === "splet" || z.vrsta === "spletNaslov" || z.vrsta === "mediji" || z.vrsta === "agent") return z.vrsta
            return (z.vrsta === "mapa" ? "datoteka" : z.vrsta) + ":" + z.kljuc
        }
        function ocene(ql) {
            var o = {}, zdaj = Date.now() / 1000
            izbire.forEach(function (x) {
                var niz = x[0], enak = niz === ql
                if (!enak && !(niz.length >= 2 && (niz.indexOf(ql) === 0 || ql.indexOf(niz) === 0))) return
                o[x[1]] = (o[x[1]] || 0) + Math.pow(0.5, Math.max(0, zdaj - x[2]) / (30 * 86400)) * (enak ? 2 : 1)
            })
            return o
        }
        function najMesto(kljuci) {          // mesto naucenega zadetka ali -1
            var o = ocene(nizUcenja(zadnjiNiz)), naj = -1, najO = 0
            for (var i = 0; i < kljuci.length; i++) {
                var v = o[kljuci[i]] || 0
                if (v > najO) { najO = v; naj = i }
            }
            return najO >= 0.5 ? naj : -1
        }
        // Besede brez locil; kratka beseda (1-2 crki) se mora ujemati z zacetkom besede, daljsa kjerkoli, sklon (vsaj
        // 5 crk) brez zadnjih dveh crk - ista pravila kot besedeIskanja/ujemaZadetek v delovna.js.
        function besede(q) { return Iskanje.SafeerIskanje.brezNaglasa(q).replace(/[^0-9a-zÀ-ɏͰ-ϿЀ-ӿ]+/g, " ").trim().split(" ").filter(function (b) { return !!b }) }
        function ujema(besedilo, bs) {
            var k = " " + Iskanje.SafeerIskanje.brezNaglasa(besedilo).replace(/[^0-9a-zÀ-ɏͰ-ϿЀ-ӿ]+/g, " ")
            return bs.length > 0 && bs.every(function (b) {
                if (k.indexOf(b.length < 3 ? " " + b : b) >= 0) return true
                return b.length >= 5 && k.indexOf(" " + b.slice(0, Math.max(4, b.length - 2))) >= 0
            })
        }
        function ocenaPrograma(p, ql) {
            var ime = Iskanje.SafeerIskanje.brezNaglasa(p.ime)
            if (ime.indexOf(ql) === 0) return 3
            if (ime.indexOf(" " + ql) >= 0 || ime.indexOf("-" + ql) >= 0) return 2
            return ime.indexOf(ql) >= 0 ? 1 : 0
        }
        // Razdelki Safeer OS: [cilj za odpriRazdelek, kljuc imena, kljucne besede brez sumnikov] (SAFEER_CILJI).
        readonly property var safeerCilji: [
            ["media", "ciljMedia", "medijski center filmi serije glasba radio tv televizija video katalog media centre movies series music"],
            ["naprave", "ciljNaprave", "safeer link naprave telefon televizor tablica povezi qr koda devices phone tablet pair"],
            ["nastavitve#blokScit", "ciljScit", "scit zascita dns oglasi sledilci blokiranje premor dovoli shield ads trackers protection block"],
            ["nastavitve", "ciljNastavitve", "nastavitve safeer os posodobitve samozagon celozaslonsko settings updates"],
            ["zapiski", "ciljZapiski", "zapiski belezke opombe notes"],
            ["sporocila", "ciljSporocila", "sporocila posta klepet messages mail chat"],
            ["splet", "ciljSplet", "splet brskalnik zaznamki web browser"]]
        readonly property var besedeNaprav: ({ tv: "tv televizor televizija television", phone: "telefon mobitel phone", tablet: "tablica tablet",
                                              windows: "windows racunalnik computer pc", linux: "linux racunalnik computer pc", mac: "mac racunalnik computer" })
        // »Prikazi na …« (glas ali tipkanje; sl, en, de, es, pt, fr, it): cilj na koncu niza (ciljMedija v delovna.js).
        readonly property var pc: ["windows", "linux", "mac"]
        readonly property var ciljiMedija: [
            [/ (na|v) (tv|televiziji|televizorju|televizor|televizijo)$/, ["tv"]], [/ na (racunalniku|racunalnik|pc|prenosniku)$/, pc],
            [/ na (tablici|tablico|tablica)$/, ["tablet"]], [/ na (telefonu|telefon|mobitelu|mobitel)$/, ["phone"]],
            [/ on (the |my )?(tv|television|telly)$/, ["tv"]], [/ on (the |my |this )?(computer|pc|laptop)$/, pc],
            [/ on (the |my )?tablet$/, ["tablet"]], [/ on (the |my )?(phone|mobile)$/, ["phone"]],
            [/ (auf|im) (dem |meinem )?(fernseher|tv|fernsehen)$/, ["tv"]], [/ auf (dem |meinem )?(computer|pc|rechner|laptop)$/, pc],
            [/ auf (dem |meinem )?tablet$/, ["tablet"]], [/ auf (dem |meinem )?(handy|telefon|smartphone)$/, ["phone"]],
            [/ en (la |mi )?(tele|television|tv)$/, ["tv"]], [/ en (el |mi )?(ordenador|computador|computadora|pc|portatil)$/, pc],
            [/ en (la |mi )?tableta$/, ["tablet"]], [/ en (el |mi )?(movil|telefono|celular)$/, ["phone"]],
            [/ n(a|o) (tv|televisao|televisor)$/, ["tv"]], [/ no (computador|pc|portatil)$/, pc],
            [/ no tablet$/, ["tablet"]], [/ no (telemovel|celular|telefone)$/, ["phone"]],
            [/ sur (la |ma )?(tele|television|tv)$/, ["tv"]], [/ sur (lordinateur|mon ordinateur|le pc|mon pc)$/, pc],
            [/ sur (la |ma )?tablette$/, ["tablet"]], [/ sur (le |mon )?(telephone|portable|mobile)$/, ["phone"]],
            [/ (sulla|in) (tv|televisione)$/, ["tv"]], [/ sul (computer|pc)$/, pc],
            [/ sul tablet$/, ["tablet"]], [/ sul (telefono|cellulare)$/, ["phone"]]]
        readonly property var glagoliPrikaza: ["prikazi", "pokazi", "predvajaj", "odpri", "zavrti", "show", "play", "open", "put", "zeige", "spiele",
                                               "offne", "muestra", "reproduce", "pon", "abre", "mostra", "reproduz", "toca", "passa",
                                               "montre", "joue", "ouvre", "lance", "riproduci", "apri", "metti"]
        function ciljMedija(q) {
            var bs = String(q || "").trim().split(/\s+/).filter(function (b) { return !!b })
            var ocisti = function (b) { return Iskanje.SafeerIskanje.brezNaglasa(b).replace(/[^0-9a-zÀ-ɏ]+/g, "") }
            var k = " " + bs.map(ocisti).join(" ")
            for (var i = 0; i < ciljiMedija.length; i++) {
                var m = k.match(ciljiMedija[i][0])
                if (!m) continue
                var ostanek = bs.slice(0, bs.length - m[0].trim().split(" ").length)
                if (ostanek.length && glagoliPrikaza.indexOf(ocisti(ostanek[0])) >= 0) ostanek = ostanek.slice(1)
                return { q: ostanek.join(" "), vrste: ciljiMedija[i][1] }
            }
            return null
        }
        property var deli: ({})
        property var sporocilaSkupine: []
        property real sporocilaCas: 0
        function izSporocil(skupine, bs) {
            return (skupine || []).filter(function (s) {
                var o = s.oseba || {}, p = s.pogovori || []
                return p.length > 0 && zadetki.ujema((o.ime || "") + " " + (o.identitete || []).map(function (x) { return x[1] || "" }).join(" ") + " "
                                                     + p.map(function (x) { return (x.zadeva || "") + " " + (x.zadnje_sporocilo || "") }).join(" "), bs)
            }).slice(0, 4)
        }
        property string spletNiz: ""          // niz, za katerega so prikazani sprotni zadetki spleta
        function isci(q) {
            q = (q || "").trim(); zadnjiNiz = q; premaknjen = false; poEnter = false
            var st = ++zahteva
            // Sprotni zadetki spleta ostanejo, dokler uporabnik niz le dopolnjuje (»linux m« -> »linux mi«), in se zamenjajo,
            // ko pridejo novi - brez utripanja ob vsaki crki (lastnik 20. 10. 2026: zadetki sproti in smiselni).
            var prejSplet = (deli.splet && spletNiz && q.length >= 3 && q.toLowerCase().indexOf(spletNiz.toLowerCase()) === 0) ? deli.splet : []
            deli = {}; caka = 0
            if (!q) { zadetkiModel.clear(); spletNiz = ""; return }
            var c = ciljMedija(q)
            cilj = c && c.q ? c : null
            if (cilj) q = cilj.q
            var bs = besede(q), ql = Iskanje.SafeerIskanje.brezNaglasa(q), o = ocene(nizUcenja(q)), linux = koren.platforma === "linux"
            // Programi in orodja za nastavitve sistema (Cinnamon, Mint) - vsaka skupina do 5 zadetkov.
            var vsi = programi.lokalni.filter(function (p) {       // programi tega racunalnika (ne izbrane naprave)
                return !p.skrit && zadetki.ujema(p.ime + " " + (p.splosno || "") + " " + (p.kljucne || []).join(" "), bs)
            }).sort(function (a, b) {
                return ((o["program:" + b.id] || 0) - (o["program:" + a.id] || 0)) || (ocenaPrograma(b, ql) - ocenaPrograma(a, ql)) || ((b.uporaba || 0) - (a.uporaba || 0))
            })
            var d = {
                programi: vsi.filter(function (p) { return !p.nastavitev }).slice(0, 5),
                nastavitve: vsi.filter(function (p) { return p.nastavitev }).slice(0, 5),
                // Izklopljena Sporocila (Prilagodi): razdelka ni med zadetki.
                safeer: q.length >= 2 && linux ? safeerCilji.filter(function (x) { return (koren.videz.sporocila !== false || x[0] !== "sporocila") && zadetki.ujema(koren.t(x[1]) + " " + x[2], bs) }).slice(0, 4) : [],
                naprave: q.length >= 2 ? koren.naprave.filter(function (n) {
                    return zadetki.ujema(n.ime, bs) || zadetki.ujema(n.ime + " " + (besedeNaprav[n.platforma] || n.platforma || ""), bs)
                }).slice(0, 4) : [],
                datoteke: [], zapiski: [], mediji: [], katalog: [], naCilj: [], sporocila: [], splet: prejSplet, naslov: ""
            }
            if (!prejSplet.length) spletNiz = ""
            deli = d
            function pocakaj(metoda, args, kam, obdelaj) {
                caka++
                koren.klic(metoda, args, function (r) {
                    if (st !== zahteva) return
                    var dd = zadetki.deli
                    zadetki.caka--
                    try { dd[kam] = obdelaj(r || []) } catch (e) {}     // nepricakovan odgovor: ta vir je brez zadetkov, Enter ne visi
                    zadetki.deli = dd; zadetki.sestavi()
                }, function () { if (st !== zahteva) return; zadetki.caka--; zadetki.sestavi() })
            }
            // Vpis, ki je spletni naslov (core/config.naslov_za_lupo - isto pravilo kot naslovna vrstica Spleta): prvi zadetek
            // »Odpri safeer.si«, pod njim »Isci v spletu« (kot omnibox Chrome in Safari; lastnik 21. 10. 2026).
            if (!cilj) pocakaj("naslovLupe", [q], "naslov", function (r) { return typeof r === "string" ? r : "" })
            if (q.length >= 2) pocakaj("isciDatoteke", [q, 6], "datoteke", function (r) { return r.slice(0, 6) })
            // Sporocila: osebe in pogovori (ime, naslov, zadeva, zadnje sporocilo) kot iskanje v aplikaciji Safeer OS (popis 3.1).
            // Seznam iz Safeer OS najvec vsakih 30 s (in po novem sporocilu), ne ob vsaki crki.
            if (linux && q.length >= 2 && koren.videz.sporocila !== false) {
                if (Date.now() - sporocilaCas < 30000) d.sporocila = izSporocil(sporocilaSkupine, bs)
                else pocakaj("sporocilaSeznam", [""], "sporocila", function (r) {
                    zadetki.sporocilaSkupine = (r && r.skupine) || []; zadetki.sporocilaCas = Date.now()
                    return zadetki.izSporocil(zadetki.sporocilaSkupine, bs)
                })
            }
            if (linux && q.length >= 2) {
                pocakaj("zapiskiSeznam", [q], "zapiski", function (r) { return r.slice(0, 4) })
                pocakaj("knjiznicaMedijev", ["", q, 0], "mediji", function (r) { return r.slice(0, 5) })
            }
            // Katalog Medijskega centra samo iz predpomnilnika na disku - med tipkanjem se virov po omrezju ne sprasuje.
            if (linux && q.length >= 3) pocakaj("mediaIsciPredpomnilnik", [q], "katalog", function (r) {
                var poNaslovu = r.filter(function (x) { return zadetki.ujema((x.naslov || "") + " " + (x.izvajalec || ""), bs) })
                return (poNaslovu.length ? poNaslovu : r).slice(0, 5)
            })
            if (linux && !cilj && q.length >= 2) pocakaj("linaNaVoljo", [], "lina", function (r) { return r === true })
            // Sprotni zadetki spleta (core/spletni_zadetki.py, lastnik 20. 10. 2026): stran rezultatov izbranega iskalnika v
            // skritem Spletu, sele ko uporabnik za trenutek neha tipkati. Ne steje v »caka«: Enter ne caka nanje.
            spletniCasovnik.stop()
            var spletOk = linux && !cilj && koren.videz.spletniZadetki !== false && Iskanje.SafeerIskanje.smeSprotniSplet(q)
            if (spletOk && q.length >= 3) {
                spletniCasovnik.niz = q; spletniCasovnik.st = st; spletniCasovnik.restart()
            }
            if (cilj) pocakaj("napraveZaMedij", [], "naCilj", function (r) {
                var izbor = r.filter(function (n) { return zadetki.cilj && zadetki.cilj.vrste.indexOf(n.platforma) >= 0 })
                if (zadetki.cilj && zadetki.cilj.vrste === zadetki.pc) izbor.unshift({ id: "", ime: koren.t("taRacunalnik"), platforma: "linux" })
                return izbor
            })
            sestavi()
        }
        // Zadetki v skupinah (vrstni red kot na delovni povrsini); vsak vnos ima skupino za naslov razdelka.
        function sestavi() {
            var d = deli, q = cilj ? cilj.q : zadnjiNiz, v = [], izbrani = zadetkiModel.count && premaknjen ? kljucZadetka(zadetkiModel.get(trenutni)) : ""
            if (cilj && caka === 0) {
                if (d.naCilj.length) d.naCilj.forEach(function (n) {
                    v.push({ vrsta: "naCilj", skupina: koren.t("skPrikaziNa"), ime: koren.t("prikaziNaVrsta", { kaj: q, ime: n.ime }), opis: "", kljuc: n.id, ikona: "",
                             podatki: JSON.stringify({ n: n, naslov: q, izberi: d.naCilj.length > 1 }) })
                })
                else v.push({ vrsta: "naCilj", skupina: koren.t("skPrikaziNa"), ime: koren.t("niNapraveCilja"), opis: "", kljuc: "", ikona: "", podatki: "{}" })
            }
            // Sprotni zadetki: uporabnik vidi, kateri iskalnik je dobil niz in kje jih izklopi (lastnik 20. 10. 2026).
            // Oznaka tudi brez zadetkov: vnos {iskalnik} brez naslova (spletni_zadetki.z_iskalnikom) pove, da je niz odsel.
            var spletOpis = (d.splet && d.splet.length && d.splet[0].iskalnik) ? koren.t("spletniOznaka", { ime: d.splet[0].iskalnik }) : koren.t("odpreVBrskalniku")
            if (d.naslov && !cilj)
                v.push({ vrsta: "spletNaslov", skupina: koren.t("skSplet"), ime: koren.t("odpriNaslov", { naslov: q }), opis: d.naslov,
                         kljuc: d.naslov, ikona: "", podatki: "{}" })
            v.push({ vrsta: "splet", skupina: koren.t("skSplet"), ime: koren.t("isciVSpletu", { q: q }), opis: spletOpis, kljuc: q, ikona: "", podatki: "{}" })
            ;(d.splet || []).filter(function (z) { return !!z.url }).forEach(function (z) {
                v.push({ vrsta: "spletZadetek", skupina: koren.t("skSplet"), ime: z.naslov || "", opis: [z.stran || "", z.odlomek || ""].filter(function (x) { return !!x }).join(" · "),
                         kljuc: z.url || "", ikona: "", podatki: "{}" })
            })
            // Safeer Agent v lupi (ce je nastavljen): ukaz z besedami, npr. »daj to na TV« - ta vrstica ali Ctrl+Enter.
            if (koren.agentNaVoljo && zadnjiNiz.length >= 2)
                v.push({ vrsta: "agent", skupina: koren.t("skAgent"), ime: koren.t("agentVprasaj", { q: zadnjiNiz }), opis: koren.t("agentOpisZadetka"),
                         kljuc: zadnjiNiz, ikona: "", podatki: "{}" })
            d.programi.forEach(function (p) { v.push({ vrsta: "program", skupina: koren.t("skProgrami"), ime: p.ime, opis: p.opis || "", kljuc: p.id, ikona: p.ikona || "", podatki: "{}" }) })
            d.nastavitve.forEach(function (p) { v.push({ vrsta: "program", skupina: koren.t("skNastavitve"), ime: p.ime, opis: p.opis || "", kljuc: p.id, ikona: p.ikona || "", podatki: "{}" }) })
            d.safeer.forEach(function (x) { v.push({ vrsta: "safeer", skupina: koren.t("skSafeer"), ime: koren.t(x[1]), opis: koren.t(x[0] === "media" ? "odprePredvajalnik" : "odpreSafeerOs"),
                                                     kljuc: x[0], ikona: "", podatki: "{}" }) })
            var bs = besede(q)
            d.naprave.forEach(function (n) {
                v.push({ vrsta: "naprava", skupina: koren.t("skNaprave"), ime: n.ime, opis: koren.t(n.datoteke ? "napravaDatoteke" : "napravaProgrami") + " · Safeer Link",
                         kljuc: n.kljuc || n.datoteke || n.programi, ikona: "", podatki: JSON.stringify({ n: n, poImenu: zadetki.ujema(n.ime, bs) }) })
            })
            d.sporocila.forEach(function (s) {
                // Pogovor, ki se ujema (oseba jih ima lahko vec); ob ujemanju po imenu osebe zadnji.
                var p = s.pogovori.filter(function (x) { return zadetki.ujema((x.zadeva || "") + " " + (x.zadnje_sporocilo || ""), bs) })[0] || s.pogovori[0]
                v.push({ vrsta: "pogovor", skupina: koren.t("skSporocila"), ime: (s.oseba || {}).ime || "", opis: p.zadnje_sporocilo || p.zadeva || "",
                         kljuc: "pogovor:" + p.kanal_id + ":" + p.id, ikona: "", podatki: "{}" })
            })
            d.datoteke.forEach(function (x) { v.push({ vrsta: x.mapa ? "mapa" : "datoteka", skupina: koren.t("skDatoteke"), ime: x.ime, opis: koren.kratkaPot(x.pot), kljuc: x.pot, ikona: "",
                                                       podatki: JSON.stringify({ vrsta: x.vrsta || "" }) }) })
            d.zapiski.forEach(function (z) { v.push({ vrsta: "zapisek", skupina: koren.t("skZapiski"), ime: z.naslov || "", opis: z.odlomek || "", kljuc: z.id, ikona: "", podatki: "{}" }) })
            d.mediji.forEach(function (m) { v.push({ vrsta: "medij", skupina: koren.t("skMediji"), ime: m.naslov || m.ime || m.pot, opis: koren.kratkaPot(m.pot || ""), kljuc: m.pot, ikona: "", podatki: "{}" }) })
            d.katalog.forEach(function (k) { v.push({ vrsta: "katalog", skupina: koren.t("skMediji"), ime: k.naslov || "", opis: k.izvajalec || koren.t("skMediji"), kljuc: k.id,
                                                      ikona: k.slika && /^https:\/\//.test(k.slika) ? k.slika : "", podatki: JSON.stringify({ k: k }) }) })
            if (q.length >= 2 && koren.platforma === "linux")
                v.push({ vrsta: "mediji", skupina: koren.t("skMediji"), ime: koren.t("isciVMedijih", { q: q }), opis: koren.t("odpreMedijski"), kljuc: q, ikona: "", podatki: "{}" })
            // Lina (samo ko poslusa): zadnja vrstica, poslje cel vpisani niz.
            if (d.lina === true)
                v.push({ vrsta: "lina", skupina: koren.t("skLina"), ime: koren.t("linaPoslji", { q: zadnjiNiz }), opis: koren.t("linaPod"), kljuc: zadnjiNiz, ikona: "", podatki: "{}" })
            zadetkiModel.clear()
            v.forEach(function (x) { zadetkiModel.append(x) })
            var i = -1
            if (izbrani) for (var j = 0; j < v.length; j++) if (kljucZadetka(v[j]) === izbrani) { i = j; break }
            trenutni = i >= 0 ? i : privzeti(v, q)
            privzetiKljuc = v[trenutni] ? kljucZadetka(v[trenutni]) : ""
            if (poEnter && caka === 0) { poEnter = false; enter() }
        }
        // Kateri zadetek odpre Enter, ce uporabnik ni izbral sam (privzetiZadetek v delovna.js): nauceno, spletni naslov
        // -> splet, »Prikazi na«, program, ime datoteke/medija/zapiska, ki se z nizom zacne, Safeer OS, naprava po imenu.
        function privzeti(v, q) {
            var naj = najMesto(v.map(kljucZadetka))
            if (naj >= 0) return naj
            var I = Iskanje.SafeerIskanje
            for (var n = 0; n < v.length; n++) if (v[n].vrsta === "spletNaslov") return n      // vpisan naslov: Enter ga odpre
            if (q && I.jeNaslov(q)) { for (var s = 0; s < v.length; s++) if (v[s].vrsta === "splet") return s }
            var RANG = { naCilj: 4, program: 3, safeer: 2, naprava: 1 }, prvi = 0, rang = 0, ocena = 0
            for (var i = 0; i < v.length; i++) {
                var x = v[i], r = RANG[x.vrsta] || 0, o = 0
                if (x.vrsta === "naprava" && !JSON.parse(x.podatki).poImenu) r = 0
                // Oseba po imenu: za programom, pred razdelki Safeer OS (kot namera »sporocila« v iskanju aplikacije).
                if (x.vrsta === "pogovor") { o = I.oceni(x.ime, q); if (o >= 70) r = 2.5 }
                if (x.vrsta === "datoteka" || x.vrsta === "mapa" || x.vrsta === "medij" || x.vrsta === "zapisek") {
                    var ime = x.ime, brez = ime.replace(/\.[^.\s]{1,8}$/, "")
                    o = Math.max(I.oceni(ime, q), I.oceni(brez, q))
                    if (o >= 70 || ((x.vrsta === "datoteka" || x.vrsta === "mapa") && I.jePotAliKoncnica(q) && o > 0)) r = 2.5
                }
                // Med enako vrednimi datotekami odloci ujemanje imena, ne vrstni red.
                if (r > rang || (r === rang && r > 0 && o > ocena)) { rang = r; ocena = o; prvi = i }
            }
            return prvi
        }
        // Enter pred prihodom vseh zadetkov: odlocimo, ko pridejo (najvec 1,5 s), kot na delovni povrsini.
        // rok: cas cakanja je potekel (npr. iskanje datotek na neodzivnem disku) - odpremo, kar je.
        function enter(rok) {
            var q = polje.text.trim()
            if (!q) return
            // Izbira (premaknjen) velja samo za niz, za katerega so zadetki; po tipkanju se najprej poisce novi niz.
            if (q !== zadnjiNiz || (!rok && !premaknjen && (casovnikIskanja.running || caka > 0))) {
                if (q !== zadnjiNiz) { casovnikIskanja.stop(); isci(q) }
                poEnter = true; enterCasovnik.restart(); return
            }
            var z = zadetkiModel.count ? zadetkiModel.get(trenutni) : null
            if (z && z.vrsta === "naCilj" && JSON.parse(z.podatki).izberi && !premaknjen) { koren.obvesti(koren.t("izberiNapravo")); return }
            if (z) izberi(trenutni); else izberiVnos({ vrsta: "splet", kljuc: q })
        }
        Timer {
            id: spletniCasovnik
            objectName: "spletniCasovnik"
            property string niz: ""
            property int st: 0
            // 0,2 s po zadnji crki (skupaj s casovnikIskanja ~0,4 s): dovolj za premor med besedami, ne caka po nepotrebnem.
            interval: 200
            onTriggered: {
                var st = spletniCasovnik.st, niz = spletniCasovnik.niz
                koren.klic("spletniZadetki", [niz], function (r) {
                    if (st !== zadetki.zahteva || !Array.isArray(r)) return
                    var dd = zadetki.deli; dd.splet = r.slice(0, 3); zadetki.deli = dd; zadetki.spletNiz = r.length ? niz : ""
                    zadetki.sestavi()
                })
            }
        }
        Timer { id: enterCasovnik; interval: 1500; onTriggered: if (zadetki.poEnter) { zadetki.poEnter = false; zadetki.enter(true) } }
        function izberi(i) {
            if (i < 0 || i >= zadetkiModel.count) return
            var z = zadetkiModel.get(i)
            izberiVnos({ vrsta: z.vrsta, kljuc: z.kljuc, ime: z.ime, podatki: z.podatki }, i)
        }
        function izberiVnos(z, i) {
            // Besedilo se je po izrisu spremenilo: Lini ne posljemo starega ukaza, ampak poiscemo znova.
            if (z.vrsta === "lina" && z.kljuc !== polje.text.trim()) { casovnikIskanja.stop(); isci(polje.text); return }
            var ql = nizUcenja(zadnjiNiz), k = kljucZadetka(z)
            if (ql && k) {
                var prvi = k === privzetiKljuc
                izbire.push([ql, k, Math.round(Date.now() / 1000), prvi])
                if (izbire.length > 500) izbire.shift()
                koren.klic("lupaZapomni", [ql, k, prvi])
            }
            var p = z.podatki ? JSON.parse(z.podatki) : {}
            if (z.vrsta === "program") koren.klic("zazeni", [z.kljuc], function (ok) { if (!ok) koren.obvesti(koren.t("niUspelo")) })
            else if (z.vrsta === "datoteka") datoteke.odpriDatotekoTegaRacunalnika({ pot: z.kljuc, ime: z.ime, mapa: false, vrsta: p.vrsta || "" })
            else if (z.vrsta === "mapa") datoteke.odpriLokalno(z.kljuc)   // mapa se odpre v Datotekah (tega racunalnika)
            else if (z.vrsta === "safeer") koren.klic("odpriRazdelek", [z.kljuc])
            else if (z.vrsta === "zapisek") koren.klic("odpriRazdelek", ["zapisek:" + z.kljuc])
            else if (z.vrsta === "pogovor") koren.klic("odpriRazdelek", [z.kljuc])     // okno Sporocila pri tem pogovoru
            else if (z.vrsta === "naprava") {
                if (p.n.datoteke) datoteke.pokaziNapravo(p.n.datoteke)
                else programi.pokaziNapravo(p.n.programi)
            }
            else if (z.vrsta === "mediji") koren.klic("odpriRazdelek", ["mediji:" + z.kljuc])
            else if (z.vrsta === "medij") koren.klic("odpriLokalniMedij", [z.kljuc], function (ok) { if (ok) koren.osveziMedij(); else koren.obvesti(koren.t("niUspelo")) })
            else if (z.vrsta === "katalog" && cilj) { prikaziKatalogNa(p.k); return }
            else if (z.vrsta === "katalog") odpriIzKataloga(p.k)
            else if (z.vrsta === "naCilj") prikaziNa(p.n, p.k, p.naslov)
            else if (z.vrsta === "agent") koren.vprasajAgenta(z.kljuc)
            else if (z.vrsta === "lina") koren.povejLini(z.kljuc, z.kljuc === govor.zadnjiGlas)
            else odpriSplet(z.kljuc)
            polje.text = ""
        }
        // Spletni zadetek: rezultati v plosci na namizju (isti vgrajeni brskalnik kot Splet); brez nje privzeti brskalnik.
        function odpriSplet(q) {
            if (koren.videz.spletVBrskalniku) {
                koren.klic("odpriVBrskalniku", [q], function (ok) { if (ok === false) koren.klic("iskanjeSplet", [q]) }, function () { koren.klic("iskanjeSplet", [q]) })
                return
            }
            koren.klic("spletNaNamizju", [q], function (ok) {
                if (ok === false) koren.klic("odpriVBrskalniku", [q], function (ok2) { if (ok2 === false) koren.klic("iskanjeSplet", [q]) },
                                             function () { koren.klic("iskanjeSplet", [q]) })
            }, function () { koren.klic("odpriVBrskalniku", [q], null, function () { koren.klic("iskanjeSplet", [q]) }) })
        }
        // Vsebina iz kataloga: glasba, radio in TV se predvajajo takoj; film ali serija se odpre v Safeer Playerju.
        function odpriIzKataloga(k) {
            if (k.vrsta === "film" || k.vrsta === "serija" || k.vrsta === "video") { koren.klic("odpriRazdelek", ["mediji:" + (k.naslov || "")]); return }
            koren.klic("mediaPredvajaj", [k.id], function (izid) {
                if (!izid || izid.napaka_koda || izid.napaka) koren.obvesti(koren.t("niUspelo")); else koren.osveziMedij()
            }, function () { koren.obvesti(koren.t("niUspelo")) })
        }
        // »Prikazi na …«: naslov (ali vnos kataloga) odpre Medijski center izbrane naprave (Link media.open); ta racunalnik
        // (id "") ga odpre tukaj.
        function prikaziNa(n, k, naslov) {
            if (!n) { koren.obvesti(koren.t("niNapraveCilja")); return }
            var kaj = k ? k.naslov : naslov
            if (!n.id) { if (k) odpriIzKataloga(k); else koren.klic("odpriRazdelek", ["mediji:" + kaj]); return }
            var m = { title: kaj, kind: k ? (k.vrsta || "") : "", year: k && k.leto ? Number(k.leto) || null : null }
            koren.klic("odpriMedijNa", [n.id, JSON.stringify(m)], function (izid) {
                var koda = izid && (izid.koda || izid.code)
                if (izid && izid.ok) koren.obvesti(koren.t("prikazanoNa", { ime: n.ime, kaj: kaj }))
                else if (koda === "neznano_dejanje" || koda === "stari_control") koren.obvesti(koren.t("napravaNeZna", { ime: n.ime }))
                else koren.obvesti(koren.t("niUspelo"))
            }, function () { koren.obvesti(koren.t("niUspelo")) })
        }
        function prikaziKatalogNa(k) {
            var n = deli.naCilj || []
            if (n.length === 1) { prikaziNa(n[0], k, k.naslov); polje.text = ""; return }
            if (!n.length) { koren.obvesti(koren.t("niNapraveCilja")); return }
            zadetkiModel.clear()
            n.forEach(function (x) {
                zadetkiModel.append({ vrsta: "naCilj", skupina: koren.t("izberiNapravo"), ime: koren.t("prikaziNaVrsta", { kaj: k.naslov, ime: x.ime }), opis: "",
                                      kljuc: x.id, ikona: "", podatki: JSON.stringify({ n: x, k: k, naslov: k.naslov }) })
            })
            trenutni = 0; premaknjen = true
            polje.forceActiveFocus()
        }
        ListView {
            id: seznamZadetkov
            objectName: "seznamZadetkov"
            anchors.fill: parent; anchors.margins: 8
            model: zadetkiModel; clip: true; interactive: contentHeight > height
            Accessible.role: Accessible.List; Accessible.name: koren.t("isci")
            section.property: "skupina"
            section.delegate: Text {
                textFormat: Text.PlainText
                required property string section
                text: section.toUpperCase(); leftPadding: 10; topPadding: 8; bottomPadding: 2
                color: Qt.darker(koren.paleta.medlo, 1.15); font.pixelSize: koren.px(10); font.letterSpacing: 1
            }
            delegate: Rectangle {
                width: seznamZadetkov.width; height: koren.px(model.opis ? 46 : 38); radius: 10
                color: index === zadetki.trenutni ? koren.prekriv(0.12) : (mz.containsMouse ? koren.prekriv(0.06) : "transparent")
                Accessible.role: Accessible.ListItem; Accessible.name: model.ime
                Row {
                    anchors.verticalCenter: parent.verticalCenter; x: 10; spacing: 12
                    Image { source: model.ikona; width: 26; height: 26; visible: model.ikona !== ""; sourceSize: Qt.size(52, 52) }
                    Text { textFormat: Text.PlainText; text: (model.vrsta === "splet" || model.vrsta === "spletNaslov") ? "🌐" : model.vrsta === "spletZadetek" ? "↗" : model.vrsta === "mapa" ? "📁" : model.vrsta === "zapisek" ? "📝" : model.vrsta === "pogovor" ? "✉"
                               : (model.vrsta === "medij" || model.vrsta === "katalog" || model.vrsta === "mediji") ? "🎵"
                               : (model.vrsta === "naprava" || model.vrsta === "naCilj") ? "📺" : (model.vrsta === "safeer" || model.vrsta === "agent" || model.vrsta === "lina") ? "✦"
                               : model.vrsta === "program" ? "▣" : "📄"
                           visible: model.ikona === ""; font.pixelSize: koren.px(18); width: 26; color: koren.paleta.medlo }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        Text { text: model.ime; textFormat: Text.PlainText; color: koren.paleta.besedilo; font.pixelSize: koren.px(14); elide: Text.ElideRight; width: seznamZadetkov.width - 70 }
                        Text { text: model.opis; textFormat: Text.PlainText; color: koren.paleta.medlo; font.pixelSize: koren.px(11); elide: Text.ElideMiddle; width: seznamZadetkov.width - 70; visible: text !== "" }
                    }
                }
                // Izbere premik kazalca, ne izris vrstice pod mirujoco misko (novi zadetki bi zamenjali, kar odpre Enter).
                // Vrstice Line kazalec sploh ne izbere (le klik ali puscica).
                MouseArea { id: mz; anchors.fill: parent; hoverEnabled: true; onClicked: zadetki.izberi(index)
                            function kazalec() {
                                var t = mapToItem(null, mouseX, mouseY), prej = zadetki.miska
                                if (prej && Math.abs(prej.x - t.x) < 1 && Math.abs(prej.y - t.y) < 1) return
                                zadetki.miska = t
                                if (prej && model.vrsta !== "lina") { zadetki.trenutni = index; zadetki.premaknjen = true }
                            }
                            onEntered: kazalec()
                            onPositionChanged: kazalec() }
            }
        }
    }

    // Pod iskanjem: Safeer Link, Sporocila (neprebrana, isto stevilo kot kuverta v pultu) in opomba o posodobitvi - vstopi,
    // ki jih je imel Domov aplikacije Safeer OS (popis 3.1, 18. 10. 2026).
    property int napravVLinku: 0
    property int sporocilNeprebranih: 0
    property string posodobitev: ""      // opis nove razlicice (dogodek »posodobitev«) ali ""
    function osveziSporocila() { if (platforma === "linux" && videz.sporocila !== false) klic("sporocilaNeprebrana", []) }
    // Varnostno osvezevanje (spremembo sicer javi dogodek »sporocilaStevilo«; brez ikone v pultu ga ni ob vsaki spremembi).
    Timer { interval: 60000; repeat: true; running: koren.platforma === "linux" && koren.videz.sporocila !== false
            onTriggered: koren.osveziSporocila() }
    Row {
        id: vrsticaCipov
        objectName: "vrsticaCipov"
        // Zlozena lupa: cipi desno od nje v isti vrstici (paneli zato zacnejo visje); razsirjena: pod njo kot prej.
        // Cipi sledijo DEJANSKEMU desnemu robu lupe (tudi med njeno animacijo): prej je imel vsak svoj izracun in ko se
        // je cip razsiril (»Safeer Link · 6 naprav«) ali se je okno spremenilo, se je cip prekrival z lupo (testni PC
        // 20. 10. 2026, aplikacija v oknu 1130 x 720).
        x: koren.lupaZlozljiva ? iskanje.x + iskanje.width + 12 : (koren.width - width) / 2
        y: koren.lupaZlozljiva ? koren.sredinaLupe - height / 2 : iskanje.y + iskanje.height + 10
        visible: !zadetki.visible && !(koren.lupaZlozljiva && koren.lupaOdprta)
        spacing: 8
        Rectangle {
            id: linkGumb
            height: koren.px(26); width: linkVrstica.width + 22; radius: height / 2
            color: ml.containsMouse || activeFocus ? koren.prekriv(0.16) : koren.plosca(koren.prosojnostPlosc)
            border.width: activeFocus ? 2 : 1
            border.color: activeFocus ? koren.paleta.fokus : koren.crta(0.12)
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: koren.t("linkNaslov")
            Keys.onReturnPressed: koren.linkKlik()
            Keys.onEnterPressed: koren.linkKlik()
            Keys.onSpacePressed: koren.linkKlik()
            Behavior on color { enabled: koren.gibanje; ColorAnimation { duration: 150 } }
            Row {
                id: linkVrstica; anchors.centerIn: parent; spacing: 7
                Rectangle { width: 7; height: 7; radius: 4; color: koren.napravVLinku > 0 ? koren.paleta.poudarek : koren.paleta.medlo; anchors.verticalCenter: parent.verticalCenter }
                Text { textFormat: Text.PlainText; objectName: "linkBesedilo"
                       text: koren.linkNepovezan() ? koren.t("linkPovezi")
                           : koren.t("link") + (koren.napravVLinku > 0 ? " · " + koren.steviloNaprav(koren.napravVLinku) : "")
                       color: koren.paleta.besedilo; font.pixelSize: koren.px(12) }
            }
            MouseArea { id: ml; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: koren.linkKlik() }
        }
        Cip {
            id: zasloniGumb
            objectName: "gumbZasloni"
            visible: koren.platforma === "linux"
            besedilo: koren.t("zasloniGumb")
            onKlik: zasloniPlosca.preklopi()
        }
        Cip {
            id: sporocilaGumb
            objectName: "gumbSporocila"
            visible: koren.platforma === "linux" && koren.videz.sporocila !== false
            besedilo: koren.t("sporocilaGumb")
            stevilo: koren.sporocilNeprebranih
            ime: koren.sporocilNeprebranih > 0 ? koren.t("sporocilaNeprebrana", { n: koren.sporocilNeprebranih }) : koren.t("sporocilaGumb")
            onKlik: koren.klic("odpriRazdelek", ["sporocila"])
        }
        Cip {
            id: posodobitevGumb
            objectName: "gumbPosodobitev"
            visible: koren.posodobitev !== "" && koren.platforma === "linux"
            poudarjen: true
            besedilo: koren.t("posodobitevNaVoljo", { opis: koren.posodobitev })
            ime: besedilo + " · " + koren.t("posodobitevOdpri")
            // Klik posodobitev izvede (lastnik 20. 12. 2026); Nastavitve samo, ce je tu ni mogoce namestiti (rocno).
            onKlik: koren.klic("posodobi", [], function (r) {
                if (r && r.ok) { koren.obvesti(koren.t("posodobitevTece")); spremljajPosodobitev.start() }
                else if (r && r.koda === "ni_novih") { koren.posodobitev = ""; koren.obvesti(koren.t("posodobitevNajnovejsa")) }
                else koren.klic("odpriRazdelek", ["nastavitve#posodobi"])
            }, function () { koren.klic("odpriRazdelek", ["nastavitve#posodobi"]) })
        }
        // Namestitev tece v ozadju (prenos, geslo, apt): ob napaki obvestilo in Nastavitve s potekom (Grok 20. 12. 2026).
        Timer {
            id: spremljajPosodobitev
            interval: 2000; repeat: true
            property int napak: 0            // Safeer OS se po namestitvi znova zazene: en odgovor manjka
            onRunningChanged: napak = 0
            onTriggered: koren.klic("posodobitveStanje", [false], function (st) {
                spremljajPosodobitev.napak = 0
                var p = st && st.posodabljanje
                if (!p || p.tece) return
                spremljajPosodobitev.stop()
                if (p.faza === "napaka") {
                    koren.obvesti(koren.t("posodobitevNapaka"))
                    koren.klic("odpriRazdelek", ["nastavitve#blokPosodobitve"])
                } else if (p) koren.posodobitev = ""
            }, function () { if (++spremljajPosodobitev.napak > 15) spremljajPosodobitev.stop() })
        }
    }


    // Zasloni naprav (Safeer Link Spaces): plosca pod cipi, stalni del namizja.
    Zasloni {
        id: zasloniPlosca
        x: Math.max(koren.rob, Math.min(vrsticaCipov.x, koren.width - width - koren.rob))
        y: koren.vrhPanelov
        z: 50
    }

    // Domaca mapa kot »~« (kot upravitelji datotek): krajse in brez uporabniskega imena na posnetkih zaslona (14. 10. 2026).
    property string dom: ""
    // Priljubljene datoteke, mape in programi, kategorije programov, razvrscanje in pogled Programov: en zapis v Safeer OS
    // (core/priljubljeno.py) za to namizje in delovno povrsino WebKit; sprememba pride kot dogodek »priljubljeno«.
    property var priljubljeno: ({ datoteke: [], programi: [], kategorije: ({}), nastavitve: ({}), izSkupine: ({}), kategorijeProgramov: [] })
    // Odgovori mostu tecejo v vec nitih: odgovor starejse spremembe lahko pride za dogodkom novejse. Stanje starejsega
    // rodu (core/priljubljeno.py »rod«) se ne uporabi - sicer bi namizje pokazalo, kar ni vec res (pregled 15. 10. 2026).
    function nastaviPriljubljeno(p) {
        if (!p || Array.isArray(p) || typeof p !== "object") return
        if (typeof p.rod === "number" && typeof priljubljeno.rod === "number" && p.rod < priljubljeno.rod) return
        priljubljeno = p
    }
    function naloziPriljubljeno() {
        if (platforma !== "linux") return
        klic("priljubljenoSeznam", [], function (p) { koren.nastaviPriljubljeno(p) })
    }
    function jePriljubljenaPot(pot) { return (priljubljeno.datoteke || []).some(function (d) { return d.pot === pot }) }
    function jePriljubljenProgram(kljuc) { return (priljubljeno.programi || []).indexOf(kljuc) >= 0 }
    // vrsta "datoteka" (podatek {pot, ime, mapa}) ali "program" (kljuc); vkljuci: true/false ali undefined (preklopi).
    function preklopiPriljubljeno(vrsta, podatek, ime, vkljuci) {
        var a = [vrsta, podatek]
        if (vkljuci === true || vkljuci === false) a.push(vkljuci)
        var bilo = vrsta === "program" ? jePriljubljenProgram(podatek) : jePriljubljenaPot(podatek.pot)
        klic("priljubljenoPreklopi", a, function (p) {
            if (!p) return
            koren.nastaviPriljubljeno(p)
            // Iz tega odgovora (ne iz koren.priljubljeno - ta je lahko ze novejsi ali odgovor ni bil uporabljen).
            var je = vrsta === "program" ? (p.programi || []).indexOf(podatek) >= 0
                                         : (p.datoteke || []).some(function (d) { return d.pot === podatek.pot })
            if (ime && je !== bilo) obvesti(t(je ? "dodanoPriljubljeno" : "odstranjenoPriljubljeno", { ime: ime }))
        }, function () { obvesti(t("niUspelo")) })
    }
    function kratkaPot(p) {
        p = p || ""
        if (!dom) return p
        return p === dom ? "~" : (p.indexOf(dom + "/") === 0 ? "~" + p.slice(dom.length) : p)
    }

    // Aplikacija v oknu (GNOME, KDE …): desnega klika na ozadje nihce ne isce - Nastavitve in Prilagodi kot gumb.
    property bool vOknu: false
    Rectangle {
        id: gumbNastavitve
        objectName: "gumbNastavitve"
        visible: koren.vOknu
        anchors.right: parent.right; anchors.rightMargin: koren.rob
        anchors.verticalCenter: iskanje.verticalCenter
        width: 40; height: 40; radius: 20
        color: mn.containsMouse || activeFocus ? koren.prekriv(0.16) : koren.plosca(koren.prosojnostPlosc)
        border.width: activeFocus ? 2 : 1
        border.color: activeFocus ? koren.paleta.fokus : koren.crta(0.12)
        Accessible.role: Accessible.Button
        Accessible.name: koren.t("nastavitve")
        activeFocusOnTab: true
        Keys.onReturnPressed: meniNamizja.popup(gumbNastavitve, 0, height + 6)
        Keys.onEnterPressed: meniNamizja.popup(gumbNastavitve, 0, height + 6)
        Keys.onSpacePressed: meniNamizja.popup(gumbNastavitve, 0, height + 6)
        Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "\u2699"; color: koren.paleta.besedilo; font.pixelSize: koren.px(20) }
        MouseArea { id: mn; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: meniNamizja.popup(gumbNastavitve, 0, gumbNastavitve.height + 6) }
        ToolTip.visible: mn.containsMouse; ToolTip.text: koren.t("nastavitve"); ToolTip.delay: 500
    }

    // ------------------------------------------------------------------ paneli
    readonly property real rob: 30
    // Prostor pultov (Linux Mint zgoraj ali spodaj): nastavi os_lupina iz delovnega obmocja zaslona (14. 10. 2026).
    property real robZgoraj: 0
    property real robSpodaj: 0
    property real robLevo: 0
    property real robDesno: 0
    // Paneli pod gumbom Safeer Link (ta zraste z vecjim besedilom sistema)
    // Zlozena lupa: ena vrstica (lupa in cipi) - paneli 26 px visje; vrh ni odvisen od tega, ali je lupa odprta.
    readonly property real vrhPanelov: lupaZlozljiva ? Math.max(robZgoraj + 80, sredinaLupe + vrsticaCipov.height / 2 + 14)
                                                     : Math.max(robZgoraj + 104, vrsticaCipov.y + vrsticaCipov.height - 2)
    // Medijski center: kaj se predvaja (lastnik, 14. 10. 2026: med glasbo je pripomocek kazal »Ni predvajanja«). Isto stanje
    // kot delovna.js in Medijski center (predvajalnikStanje: domaci predvajalnik, skladba s seznama v vgradnem predvajalniku
    // YouTuba ali Spotify). Spremembe in napredek med predvajanjem (vsako sekundo) poslje Safeer OS sam z dogodkom
    // »predvajalnik« (Linux); branje ob zagonu, ob vrnitvi Safeer OS in na 30 s je le varovalka. Prej vsake 3 s (1 s med
    // predvajanjem, poleg dogodkov): meritev 19. 10. 2026 v mirovanju - polovica bujenj lupine in tretjina klicev Safeer OS.
    // Drugje (Windows) ostane branje kot prej.
    property var medij: ({})
    readonly property bool medijIgra: !!medij.naslov && medij.stanje !== "ustavljeno"
    // Odgovori tecejo vsak v svoji niti: starejsi od ze prejetega (tudi od dogodka) ne velja, sicer bi drsnik skocil nazaj.
    property int medijKlic: 0
    property int medijOdgovor: 0
    function prejmiMedij(st, p) { if (st < medijOdgovor) return; medijOdgovor = st; medij = p || {} }
    function osveziMedij() { var st = ++medijKlic; koren.klic("predvajalnikStanje", [], function (p) { koren.prejmiMedij(st, p) }) }
    function medijUkaz(u, v) { koren.klic("predvajalnikUkaz", v === undefined ? [u] : [u, v], function () { koren.osveziMedij() }) }
    // Premik po posnetku samo, ce ga predvajalnik res zna (kot drsnik vrstice »Predvaja se« v Medijskem centru): ne prenos v
    // zivo; Spotify med oglasom nima trajanja. Prej je bil napredek na namizju le prikaz (popis 3.1, 18. 10. 2026).
    // Ukaze skok, ustavi in predvajaj <n> pozna most na Linuxu (safeer_os._medijski_ukaz); drugje gumbov ni.
    readonly property bool medijLinux: medijIgra && platforma === "linux"
    readonly property bool medijPremik: medijLinux && Number(medij.trajanje) > 0 && !medij.zivo
                                        && medij.vrsta !== "tv" && medij.vrsta !== "radio"
    function casMedija(s) {
        s = Math.max(0, Math.floor(Number(s) || 0))
        var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = ("0" + s % 60).slice(-2)
        return h ? h + ":" + ("0" + m).slice(-2) + ":" + x : m + ":" + x
    }
    // Klik na ovitek: video ali vgradni predvajalnik spet v oknu; kar okna nima (glasba), odpre Medijski center.
    function odpriPredvajanje() {
        koren.klic("predvajalnikUkaz", ["odpri"], function (ok) { if (ok !== true) koren.klic("odpriRazdelek", ["media"]) },
                   function () { koren.klic("odpriRazdelek", ["media"]) })
    }
    // Glasnost privzetega izhoda (isti pactl/wpctl kot vrstica Medijskega centra in hitre nastavitve): beremo ob odprtju.
    property var zvokSistema: null
    // Odgovori tecejo vsak v svoji niti: velja samo zadnji, starejsi bi drsnik ali stevilo naprav vrnil nazaj.
    property var zadnjiKlic: ({})
    function klicZadnji(metoda, argumenti, ok) {
        var st = zadnjiKlic[metoda] = (zadnjiKlic[metoda] || 0) + 1
        klic(metoda, argumenti, function (r) { if (st === koren.zadnjiKlic[metoda]) ok(r) })
    }
    function naloziGlasnost() { klicZadnji("zvokGlasnost", [], function (z) { koren.zvokSistema = z || null }) }
    // Spotify polozaja ne javlja z dogodki (samo menjavo skladbe): med njegovim predvajanjem beremo vsako sekundo.
    Timer { interval: koren.platforma === "linux" && !(koren.medij.spotify && koren.medij.stanje === "predvaja") ? 30000 : koren.medij.stanje === "predvaja" ? 1000 : 3000
            running: true; repeat: true; triggeredOnStart: true; onTriggered: koren.osveziMedij() }
    function opisMedija() {
        var p = koren.medij
        if (!koren.medijIgra) return koren.t("medijOpis")
        var deli = [p.stanje === "napaka" ? koren.t("napakaPredvajanja") : p.stanje === "premor" ? koren.t("vPremoru")
                    : (p.vrsta === "tv" || p.vrsta === "radio") ? koren.t("vZivo") : koren.t("predvaja")]
        if (p.izvajalec) deli.push(p.izvajalec)
        if (p.izvor) deli.push(p.izvor)
        var izh = koren.izhodZ ? Izhod.SafeerIzhod.aktivna(koren.izhodZ) : null
        if (izh && izh.vrsta !== "racunalnik") deli.push(koren.t("predvajaNa", { ime: izh.ime }))
        return deli.join(" · ")
    }
    // Kam gre zvok (izhod.js, isto kot »Predvajaj na …« v Medijskem centru): ob predvajanju vsakih 15 s za znak na gumbu.
    property var izhodZ: null
    function naloziIzhode() { koren.klic("zvok", [], function (z) { koren.izhodZ = z || {}; izhodi.narisi() }) }
    Timer { interval: 15000; running: koren.medijIgra && !izhodi.visible; repeat: true; triggeredOnStart: true; onTriggered: koren.naloziIzhode() }
    function pozneje(ms, fn) {
        var c = Qt.createQmlObject("import QtQuick; Timer { repeat: false }", koren)
        c.interval = ms
        c.triggered.connect(function () { fn(); c.destroy() })
        c.start()
    }
    readonly property var ikone: ({
        prejsnja: "M6 5v14 M19 5 9 12l10 7z", naslednja: "M18 5v14 M5 5l10 7-10 7z",
        predvajaj: "M7 4.5v15l12.5-7.5z", premor: "M6.5 5h3.2v14H6.5z M14.3 5h3.2v14h-3.2z",
        oddajaj: "M3 8V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-5 M3 12a8 8 0 0 1 8 8 M3 16a4 4 0 0 1 4 4 M3 20h.01",
        ponovno: "M20 12a8 8 0 1 1-2.3-5.7 M20 4v5h-5",
        racunalnik: "M3 4h18v13H3z M3 14h18 M9 21h6", naprava: "M3 4h18v12H3z M8 20h8 M12 16v4",
        zvocnik: "M4 9v6h4l5 4V5L8 9z M16 9a4 4 0 0 1 0 6 M18.5 6.5a8 8 0 0 1 0 11", kljukica: "M5 12.5l4.5 4.5L19 7.5",
        utisan: "M4 9v6h4l5 4V5L8 9z M16 9l5 6 M21 9l-5 6", ustavi: "M6.5 6.5h11v11h-11z", odpri: "M14 4h6v6 M20 4l-9 9 M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5", vrsta: "M4 6h16 M4 12h16 M4 18h10 M18 16v5l3-2.5z" })
    Steklo {
        id: medijski
        objectName: "medijski"
        zamegljeno: zamegljeno
        x: koren.robLevo + koren.rob; y: koren.vrhPanelov
        width: (koren.width - koren.robLevo - koren.robDesno - 3 * koren.rob) * 0.44; height: Math.max(150, medijVsebina.implicitHeight + 36)
        Column {
            id: medijVsebina
            anchors.fill: parent; anchors.margins: 18; spacing: 10
            RowLayout {
                width: parent.width; spacing: 6
                Text { textFormat: Text.PlainText; text: koren.t("medijski"); color: koren.paleta.besedilo; font.pixelSize: koren.px(16); font.bold: true; Layout.fillWidth: true
                       elide: Text.ElideRight }
                // Cakalna vrsta domacega predvajalnika (skladbe in videi iz Datotek ali knjiznice): izbira z misko ali tipkami.
                GumbIkona {
                    id: gumbVrsta
                    objectName: "medijVrsta"
                    visible: koren.medijLinux && (koren.medij.skupaj || 0) > 1 && (koren.medij.vrstaSeznam || []).length > 0
                    pot: koren.ikone.vrsta; width: 30; height: 30; velikostIkone: 17
                    ime: koren.t("cakalnaVrsta")
                    Accessible.role: Accessible.ButtonMenu
                    onKlik: vrstaPopup.visible ? vrstaPopup.close() : vrstaPopup.open()
                }
                GumbIkona {
                    id: gumbGlasnost
                    objectName: "medijGlasnost"
                    visible: koren.medijLinux
                    pot: koren.zvokSistema && koren.zvokSistema.utisan ? koren.ikone.utisan : koren.ikone.zvocnik
                    width: 30; height: 30; velikostIkone: 17
                    ime: koren.t("glasnost")
                    Accessible.role: Accessible.ButtonMenu
                    onKlik: glasnostPopup.visible ? glasnostPopup.close() : glasnostPopup.open()
                }
                GumbIkona {
                    id: gumbIzhod
                    objectName: "medijIzhod"
                    readonly property var aktivna: koren.izhodZ ? Izhod.SafeerIzhod.aktivna(koren.izhodZ) : null
                    pot: koren.ikone.oddajaj; width: 30; height: 30; velikostIkone: 17
                    vklopljen: !!aktivna && aktivna.vrsta !== "racunalnik"
                    ime: vklopljen ? koren.t("predvajaNa", { ime: aktivna.ime }) : koren.t("predvajajNa")
                    Accessible.role: Accessible.ButtonMenu
                    onKlik: izhodi.visible ? izhodi.close() : izhodi.open()
                }
                // Ozka plosca (okno 960 px, zaslon 1024 px): gumb z napisom postane ikona, naslov ostane berljiv (posnetek 18. 10. 2026).
                Gumb { visible: medijski.width >= koren.px(470); besedilo: koren.t("odpriMedijski"); onKlik: koren.klic("odpriRazdelek", ["media"]) }
                GumbIkona {
                    objectName: "medijOdpriIkona"
                    visible: medijski.width < koren.px(470)
                    pot: koren.ikone.odpri; width: 30; height: 30; velikostIkone: 16; ime: koren.t("odpriMedijski")
                    onKlik: koren.klic("odpriRazdelek", ["media"])
                }
            }
            RowLayout {
                width: parent.width; spacing: 14
                Item {
                    id: ovitek
                    objectName: "medijOvitek"
                    Layout.preferredWidth: 54; Layout.preferredHeight: 54
                    // Med predvajanjem je ovitek gumb: pokaze, kar se predvaja (video v oknu ali Medijski center).
                    activeFocusOnTab: koren.medijLinux
                    Accessible.role: Accessible.Button
                    Accessible.name: koren.t("odpriPredvajanje")
                    Accessible.onPressAction: if (koren.medijLinux) koren.odpriPredvajanje()
                    Keys.onReturnPressed: if (koren.medijLinux) koren.odpriPredvajanje()
                    Keys.onEnterPressed: if (koren.medijLinux) koren.odpriPredvajanje()
                    Keys.onSpacePressed: if (koren.medijLinux) koren.odpriPredvajanje()
                    Rectangle {
                        anchors.fill: parent; radius: 12
                        gradient: Gradient { GradientStop { position: 0; color: koren.paleta.poudarek } GradientStop { position: 1; color: koren.paleta.vnos } }
                        Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "♫"; color: koren.paleta.besedilo; font.pixelSize: koren.px(24) }
                    }
                    // Naslovnica iz kataloga (ce jo predvajalnik pozna), z zaobljenimi robovi kot znak.
                    Image {
                        id: slikaOvitka
                        objectName: "medijSlika"
                        anchors.fill: parent; visible: false; layer.enabled: true
                        source: koren.medijIgra && koren.medij.slika ? koren.medij.slika : ""
                        fillMode: Image.PreserveAspectCrop; asynchronous: true; sourceSize: Qt.size(108, 108)
                    }
                    Shape {
                        objectName: "medijSlikaUcinek"
                        anchors.fill: parent
                        visible: slikaOvitka.status === Image.Ready
                        ShapePath {
                            strokeColor: "transparent"; fillItem: slikaOvitka
                            PathRectangle { width: 54; height: 54; radius: 12 }
                        }
                    }
                    Rectangle {
                        anchors.fill: parent; radius: 12; color: "transparent"
                        border.width: ovitek.activeFocus ? 2 : 0; border.color: koren.paleta.fokus
                    }
                    MouseArea { anchors.fill: parent; enabled: koren.medijLinux; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: koren.odpriPredvajanje()
                                ToolTip.visible: containsMouse; ToolTip.text: koren.t("odpriPredvajanje"); ToolTip.delay: 500 }
                }
                Column {
                    Layout.fillWidth: true; spacing: 4
                    Text {
                        textFormat: Text.PlainText
                        objectName: "medijNaslov"
                        width: parent.width; elide: Text.ElideRight
                        text: koren.medijIgra ? koren.medij.naslov : koren.t("niPredvajanja")
                        color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true
                    }
                    Text {
                        textFormat: Text.PlainText
                        objectName: "medijOpis"
                        width: parent.width; elide: Text.ElideRight
                        text: koren.opisMedija()
                        color: koren.paleta.medlo; font.pixelSize: koren.px(12)
                    }
                }
                Row {
                    spacing: 4; visible: koren.medijIgra
                    GumbIkona {
                        objectName: "medijPrejsnja"
                        pot: koren.ikone.prejsnja; polnilo: true; ime: koren.t("prejsnja")
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: !!koren.medij.vrstaStrani || koren.medij.indeks > 0
                        onKlik: koren.medijUkaz("prejsnja")
                    }
                    GumbIkona {
                        objectName: "medijPremor"
                        width: 42; height: 42; velikostIkone: 18; poudarjen: true; polnilo: true
                        pot: koren.medij.stanje === "predvaja" ? koren.ikone.premor : koren.ikone.predvajaj
                        ime: koren.medij.stanje === "predvaja" ? koren.t("premor") : koren.t("nadaljuj")
                        onKlik: koren.medijUkaz("premor")
                    }
                    GumbIkona {
                        objectName: "medijNaslednja"
                        pot: koren.ikone.naslednja; polnilo: true; ime: koren.t("naslednja")
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: !!koren.medij.vrstaStrani || koren.medij.indeks < (koren.medij.skupaj || 0) - 1
                        onKlik: koren.medijUkaz("naslednja")
                    }
                    GumbIkona {
                        objectName: "medijUstavi"
                        visible: koren.platforma === "linux"
                        pot: koren.ikone.ustavi; polnilo: true; ime: koren.t("ustaviMedij"); velikostIkone: 15
                        anchors.verticalCenter: parent.verticalCenter
                        onKlik: koren.medijUkaz("ustavi")
                    }
                }
            }
            // Polozaj samo, ce ga predvajalnik pozna (ne tok v zivo) - brez laznega drsnika.
            // Premik: miska (klik ali vlecenje) ali puscici levo/desno po 10 s; casa sta levo in desno kot v Medijskem centru.
            RowLayout {
                objectName: "medijNapredek"
                visible: koren.medijIgra && Number(koren.medij.trajanje) > 0
                width: parent.width; spacing: 8
                Text { textFormat: Text.PlainText; objectName: "medijCas"; text: koren.casMedija(drsnikMedija.pressed ? drsnikMedija.value : koren.medij.pozicija)
                       color: koren.paleta.medlo; font.pixelSize: koren.px(11); font.family: "monospace" }
                Slider {
                    id: drsnikMedija
                    objectName: "medijDrsnik"
                    Layout.fillWidth: true; implicitHeight: 18
                    from: 0; to: Math.max(1, Number(koren.medij.trajanje) || 1); stepSize: 10
                    enabled: koren.medijPremik; focusPolicy: Qt.StrongFocus
                    Accessible.name: koren.t("polozajPredvajanja") + " " + koren.casMedija(value) + " / " + koren.casMedija(to)
                    Binding on value { value: Number(koren.medij.pozicija) || 0; when: !drsnikMedija.pressed && !poTipki.running; restoreMode: Binding.RestoreNone }
                    // Tipkovnica premakne takoj, miska ob spustu (med vlecenjem tece cas naprej, drsnik ne skace).
                    // Po tipki drsnik kratko ne sledi predvajalniku: naslednja puscica bi sicer stela od starega polozaja.
                    Timer { id: poTipki; interval: 1500 }
                    onMoved: if (!pressed) { poTipki.restart(); koren.medijUkaz("skok", value) }
                    onPressedChanged: if (!pressed && enabled) koren.medijUkaz("skok", value)
                    background: Rectangle {
                        x: drsnikMedija.leftPadding; y: drsnikMedija.topPadding + drsnikMedija.availableHeight / 2 - height / 2
                        width: drsnikMedija.availableWidth; height: 4; radius: 2; color: koren.prekriv(0.12)
                        Rectangle { width: drsnikMedija.visualPosition * parent.width; height: parent.height; radius: 2; color: koren.paleta.poudarek }
                    }
                    handle: Rectangle {
                        x: drsnikMedija.leftPadding + drsnikMedija.visualPosition * (drsnikMedija.availableWidth - width)
                        y: drsnikMedija.topPadding + drsnikMedija.availableHeight / 2 - height / 2
                        width: 12; height: 12; radius: 6; color: koren.paleta.besedilo
                        border.width: drsnikMedija.activeFocus ? 2 : 0; border.color: koren.paleta.fokus
                        visible: drsnikMedija.enabled && (drsnikMedija.hovered || drsnikMedija.pressed || drsnikMedija.activeFocus)
                    }
                }
                Text { textFormat: Text.PlainText; objectName: "medijTrajanje"; text: koren.casMedija(koren.medij.trajanje)
                       color: koren.paleta.medlo; font.pixelSize: koren.px(11); font.family: "monospace" }
            }
        }
    }

    // Cakalna vrsta domacega predvajalnika (isti seznam kot plosca »Cakalna vrsta« v Medijskem centru): okno okoli
    // trenutne skladbe; Enter, preslednica ali klik predvaja izbrano. Escape ali klik drugam zapre.
    Popup {
        id: vrstaPopup
        objectName: "vrstaPopup"
        parent: gumbVrsta
        x: gumbVrsta.width - width; y: gumbVrsta.height + 8
        width: 330; padding: 12
        modal: false; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        readonly property int zacetek: koren.medij.zacetniIndeks || 0
        function izberi(i) { if (i >= 0) koren.medijUkaz("predvajaj", zacetek + i) }
        // Medij se osvezi vsako sekundo (polozaj); seznam se zamenja samo, ko so v njem res druge skladbe - sicer bi izbira
        // s tipkovnico skakala na prvo in Enter bi predvajal napacno.
        readonly property string podpis: JSON.stringify(koren.medij.vrstaSeznam || [])
        onPodpisChanged: zamenjajVrsto()
        Component.onCompleted: zamenjajVrsto()
        onOpened: { naTrenutno(); seznamVrste.forceActiveFocus() }
        // Izbira ostane na isti skladbi (vnosi nimajo oznake: enak vnos, najblizji prejsnjemu mestu v celi vrsti); ce je
        // ni vec, gre na tisto, ki igra. ListView jo ob novem modelu postavi na zacetek.
        property var vrsta: []
        property int zacetekModela: 0
        function zamenjajVrsto() {
            var izbrana = JSON.stringify(vrsta[seznamVrste.currentIndex])
            var mesto = zacetekModela + seznamVrste.currentIndex, nova = -1
            var novaVrsta = JSON.parse(podpis)
            zacetekModela = koren.medij.zacetniIndeks || 0
            novaVrsta.forEach(function (v, i) {
                if (JSON.stringify(v) === izbrana && (nova < 0 || Math.abs(zacetekModela + i - mesto) < Math.abs(zacetekModela + nova - mesto))) nova = i
            })
            vrsta = novaVrsta
            if (nova < 0) naTrenutno()
            else { seznamVrste.currentIndex = nova; seznamVrste.positionViewAtIndex(nova, ListView.Contain) }
        }
        function naTrenutno() {
            seznamVrste.currentIndex = Math.max(0, Math.min((koren.medij.indeks || 0) - zacetek, seznamVrste.count - 1))
            seznamVrste.positionViewAtIndex(seznamVrste.currentIndex, ListView.Contain)
        }
        onClosed: gumbVrsta.forceActiveFocus()
        background: Rectangle { radius: 14; color: koren.paleta.vnos; border.color: koren.crta(0.14) }
        contentItem: Column {
            spacing: 8
            RowLayout {
                width: parent.width
                Text { textFormat: Text.PlainText; text: koren.t("cakalnaVrsta"); color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true; Layout.fillWidth: true }
                Text { textFormat: Text.PlainText; text: String(koren.medij.skupaj || 0); color: koren.paleta.medlo; font.pixelSize: koren.px(12) }
            }
            ListView {
                id: seznamVrste
                objectName: "seznamVrste"
                width: parent.width; height: Math.min(contentHeight, 300)
                model: vrstaPopup.vrsta; clip: true; spacing: 2
                keyNavigationEnabled: true; activeFocusOnTab: true
                Accessible.role: Accessible.List; Accessible.name: koren.t("cakalnaVrsta")
                Keys.onReturnPressed: vrstaPopup.izberi(currentIndex)
                Keys.onEnterPressed: vrstaPopup.izberi(currentIndex)
                Keys.onSpacePressed: vrstaPopup.izberi(currentIndex)
                delegate: Rectangle {
                    id: vrsticaVrste
                    required property var modelData
                    required property int index
                    readonly property bool zdaj: vrstaPopup.zacetek + index === koren.medij.indeks
                    readonly property bool izbran: seznamVrste.activeFocus && index === seznamVrste.currentIndex
                    readonly property string pod: modelData.vrsta === "tv" || modelData.vrsta === "radio" ? koren.t("vZivo")
                                                  : (modelData.izvor || koren.t("medijTaRacunalnik"))
                    width: seznamVrste.width; height: 44; radius: 10
                    color: zdaj ? koren.poudarekA(0.22) : (izbran || mv.containsMouse) ? koren.prekriv(0.10) : "transparent"
                    border.width: izbran ? 2 : 0; border.color: koren.paleta.poudarek
                    Accessible.role: Accessible.ListItem
                    Accessible.name: modelData.naslov + ", " + pod
                    Accessible.selected: index === seznamVrste.currentIndex
                    Text {
                        textFormat: Text.PlainText
                        x: 10; width: 26; anchors.verticalCenter: parent.verticalCenter; horizontalAlignment: Text.AlignHCenter
                        text: vrsticaVrste.zdaj ? "♫" : String(vrstaPopup.zacetek + vrsticaVrste.index + 1)
                        color: vrsticaVrste.zdaj ? koren.paleta.poudarek : koren.paleta.medlo; font.pixelSize: koren.px(12)
                    }
                    Column {
                        x: 44; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 54; spacing: 2
                        Text { textFormat: Text.PlainText; text: vrsticaVrste.modelData.naslov || ""; width: parent.width; elide: Text.ElideRight
                               color: koren.paleta.besedilo; font.pixelSize: koren.px(13); font.bold: vrsticaVrste.zdaj }
                        Text { textFormat: Text.PlainText; text: vrsticaVrste.pod; width: parent.width; elide: Text.ElideRight; color: koren.paleta.medlo; font.pixelSize: koren.px(11) }
                    }
                    MouseArea { id: mv; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { seznamVrste.currentIndex = vrsticaVrste.index; vrstaPopup.izberi(vrsticaVrste.index) } }
                }
            }
        }
    }

    // Glasnost privzetega izhoda in utisaj (kot drsnik v vrstici Medijskega centra): drsnik s puscicami po 5 %.
    Popup {
        id: glasnostPopup
        objectName: "glasnostPopup"
        parent: gumbGlasnost
        x: gumbGlasnost.width - width; y: gumbGlasnost.height + 8
        width: 280; padding: 12
        modal: false; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        onOpened: { koren.naloziGlasnost(); drsnikGlasnosti.forceActiveFocus() }
        onClosed: gumbGlasnost.forceActiveFocus()
        background: Rectangle { radius: 14; color: koren.paleta.vnos; border.color: koren.crta(0.14) }
        Timer { id: casovnikGlasnosti; interval: 120
                onTriggered: koren.klic("glasnost", [Math.round(drsnikGlasnosti.value)], function () { koren.naloziGlasnost() },
                                         function () { koren.naloziGlasnost(); koren.obvesti(koren.t("niUspelo")) }) }
        contentItem: RowLayout {
            spacing: 8
            GumbIkona {
                objectName: "glasnostUtisaj"
                readonly property bool utisan: !!(koren.zvokSistema && koren.zvokSistema.utisan)
                pot: utisan ? koren.ikone.utisan : koren.ikone.zvocnik; vklopljen: utisan
                width: 30; height: 30; velikostIkone: 17
                ime: koren.t(utisan ? "vklopiZvok" : "utisaj")
                onKlik: koren.klic("utisaj", [], function () { koren.naloziGlasnost() })
            }
            Slider {
                id: drsnikGlasnosti
                objectName: "drsnikGlasnosti"
                Layout.fillWidth: true; implicitHeight: 22
                from: 0; to: 100; stepSize: 5
                enabled: !!koren.zvokSistema
                Accessible.name: koren.t("glasnost") + " " + Math.round(value) + " %"
                Binding on value { value: koren.zvokSistema ? Math.min(100, Number(koren.zvokSistema.glasnost) || 0) : 0
                                   when: !drsnikGlasnosti.pressed && !casovnikGlasnosti.running; restoreMode: Binding.RestoreNone }
                onMoved: casovnikGlasnosti.restart()
                background: Rectangle {
                    x: drsnikGlasnosti.leftPadding; y: drsnikGlasnosti.topPadding + drsnikGlasnosti.availableHeight / 2 - height / 2
                    width: drsnikGlasnosti.availableWidth; height: 4; radius: 2; color: koren.prekriv(0.12)
                    Rectangle { width: drsnikGlasnosti.visualPosition * parent.width; height: parent.height; radius: 2; color: koren.paleta.poudarek }
                }
                handle: Rectangle {
                    x: drsnikGlasnosti.leftPadding + drsnikGlasnosti.visualPosition * (drsnikGlasnosti.availableWidth - width)
                    y: drsnikGlasnosti.topPadding + drsnikGlasnosti.availableHeight / 2 - height / 2
                    width: 14; height: 14; radius: 7; color: koren.paleta.besedilo
                    border.width: drsnikGlasnosti.activeFocus ? 2 : 0; border.color: koren.paleta.fokus
                }
            }
            Text { textFormat: Text.PlainText; objectName: "glasnostOdstotek"; text: Math.round(drsnikGlasnosti.value) + " %"; color: koren.paleta.medlo; font.pixelSize: koren.px(12)
                   Layout.preferredWidth: koren.px(40); horizontalAlignment: Text.AlignRight }
        }
    }

    // »Predvajaj na …«: ta racunalnik, naprave v Safeer Linku in zvocniki v omrezju (izhod.js). Escape ali klik drugam zapre;
    // puscici gor/dol, Enter ali preslednica izbere.
    Popup {
        id: izhodi
        objectName: "izhodiPopup"
        parent: gumbIzhod
        x: gumbIzhod.width - width; y: gumbIzhod.height + 8
        width: 330; padding: 12
        modal: false; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        property var st: Izhod.SafeerIzhod.novoStanje()
        property var moznosti: []
        property string stanjeBesedilo: ""
        property bool isce: false           // izhod.js pise v st (navaden objekt): vezave berejo to lastnost
        function gost() {
            return { klic: function (m, a, ok, napaka) { koren.klic(m, a, ok, napaka) },
                     // Slovar namizja nima kljuca filmNaNapravo (ima ga besedila.js Safeer OS): isto pove predvajaNa.
                     obvesti: function (k, z) { koren.obvesti(koren.t(k === "filmNaNapravo" ? "predvajaNa" : k, z)) },
                     osvezi: function () { koren.naloziIzhode() }, narisi: function () { izhodi.narisi() },
                     pozneje: function (ms, fn) { koren.pozneje(ms, fn) },
                     // Film, serija ali TV gre na napravo s sliko (predvajajNaNapravo), glasba samo z zvokom - kot v
                     // os.js in delovna.js. Brez tega je izbira naprave med filmom poslala samo zvok.
                     video: function () { var p = koren.medij; return !!(p && p.stanje !== "ustavljeno" && /^(video|tv|film|serija|filmi|serije|dvd)$/.test(p.vrsta || "")) } }
        }
        function narisi() {
            var z = koren.izhodZ, i = seznamIzhodov.currentIndex, id = (moznosti[i] || {}).id
            moznosti = z ? Izhod.SafeerIzhod.moznosti(z) : []
            // Izbira sledi napravi: nova naprava visje na seznamu ne sme zamenjati, kam gre Enter.
            var n = moznosti.map(function (m) { return m.id }).indexOf(id)
            seznamIzhodov.currentIndex = n >= 0 ? n : Math.max(0, Math.min(i, moznosti.length - 1))
            isce = !!st.isce
            stanjeBesedilo = !z ? koren.t("izhodNalagam") : st.isce ? koren.t("zvokIscem")
                           : Izhod.SafeerIzhod.imaDruge(z) ? "" : koren.t("zvokNiIzhodov")
        }
        function opis(m) {
            if (st.caka && st.caka === m.id && !m.aktiven) return koren.t("zvokPovezujem")
            var pod = m.vrsta === "racunalnik" ? m.pod : m.vrsta === "zvocnik" ? koren.t("zvokZvocnik") + (m.model ? " · " + m.model : "") : "Safeer Link"
            if (m.aktiven && m.stanje) return koren.t(m.stanje === "tece" ? "zvokPredvaja" : "zvokPovezujem") + " · " + pod
            if (st.potrdi[m.id]) return koren.t("zvokZvocnikPreklopi", { vir: st.potrdi[m.id] })
            return pod
        }
        function izberi(i) { if (i >= 0 && i < moznosti.length) Izhod.SafeerIzhod.izberi(st, moznosti[i], koren.izhodZ, gost()) }
        onOpened: {
            st.potrdi = {}                   // privolitev velja samo, dokler je seznam odprt
            narisi()
            for (var i = 0; i < moznosti.length; i++) if (moznosti[i].aktiven) seznamIzhodov.currentIndex = i
            seznamIzhodov.forceActiveFocus()
            koren.klic("zvok", [], function (z) {
                koren.izhodZ = z || {}; izhodi.narisi()
                if (!((koren.izhodZ.link || {}).zvocniki || []).length && !izhodi.st.isce && izhodi.visible) Izhod.SafeerIzhod.isci(izhodi.st, izhodi.gost())
            })
        }
        onClosed: gumbIzhod.forceActiveFocus()
        Timer { interval: 3000; running: izhodi.visible; repeat: true; onTriggered: koren.naloziIzhode() }
        background: Rectangle { radius: 14; color: koren.paleta.vnos; border.color: koren.crta(0.14) }
        contentItem: Column {
            spacing: 8
            RowLayout {
                width: parent.width
                Text { textFormat: Text.PlainText; text: koren.t("predvajajNaNaslov"); color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true; Layout.fillWidth: true }
                GumbIkona {
                    objectName: "izhodIsci"
                    pot: koren.ikone.ponovno; width: 30; height: 30; velikostIkone: 16; ime: koren.t("zvokIsci")
                    enabled: !izhodi.isce
                    onKlik: Izhod.SafeerIzhod.isci(izhodi.st, izhodi.gost())
                }
            }
            ListView {
                id: seznamIzhodov
                objectName: "seznamIzhodov"
                width: parent.width; height: Math.min(contentHeight, 300)
                model: izhodi.moznosti; clip: true; spacing: 2
                keyNavigationEnabled: true; activeFocusOnTab: true
                Accessible.role: Accessible.List; Accessible.name: koren.t("predvajajNaNaslov")
                Keys.onReturnPressed: izhodi.izberi(currentIndex)
                Keys.onEnterPressed: izhodi.izberi(currentIndex)
                Keys.onSpacePressed: izhodi.izberi(currentIndex)
                delegate: Rectangle {
                    id: vrsticaIzhoda
                    required property var modelData
                    required property int index
                    readonly property bool izbran: seznamIzhodov.activeFocus && index === seznamIzhodov.currentIndex
                    readonly property string ime: modelData.vrsta === "racunalnik" ? koren.t("taRacunalnik") : modelData.ime
                    readonly property string pod: izhodi.opis(modelData)
                    width: seznamIzhodov.width; height: 50; radius: 10
                    color: modelData.aktiven ? koren.poudarekA(0.22) : (izbran || mi.containsMouse) ? koren.prekriv(0.10) : "transparent"
                    border.width: izbran ? 2 : 0; border.color: koren.paleta.poudarek
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: ime + (pod ? ", " + pod : "")
                    Accessible.checked: !!modelData.aktiven
                    Shape {
                        x: 12; anchors.verticalCenter: parent.verticalCenter; width: 24; height: 24; scale: 0.9
                        ShapePath {
                            strokeColor: vrsticaIzhoda.modelData.aktiven ? koren.paleta.poudarek : koren.paleta.medlo; strokeWidth: 1.8
                            fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                            PathSvg { path: koren.ikone[vrsticaIzhoda.modelData.vrsta] || "" }
                        }
                    }
                    Column {
                        x: 48; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 48 - 36; spacing: 2
                        Text { textFormat: Text.PlainText; text: vrsticaIzhoda.ime; color: koren.paleta.besedilo; font.pixelSize: koren.px(13); font.bold: true; width: parent.width; elide: Text.ElideRight }
                        Text { textFormat: Text.PlainText; text: vrsticaIzhoda.pod; visible: text !== ""; color: koren.paleta.medlo; font.pixelSize: koren.px(11); width: parent.width; elide: Text.ElideRight }
                    }
                    Shape {
                        visible: !!vrsticaIzhoda.modelData.aktiven
                        anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 24; height: 24; scale: 0.8
                        ShapePath { strokeColor: koren.paleta.poudarek; strokeWidth: 2; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                                    PathSvg { path: koren.ikone.kljukica } }
                    }
                    MouseArea { id: mi; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { seznamIzhodov.currentIndex = vrsticaIzhoda.index; izhodi.izberi(vrsticaIzhoda.index) } }
                }
            }
            Text {
                textFormat: Text.PlainText
                objectName: "izhodStanje"
                width: parent.width; wrapMode: Text.WordWrap; visible: text !== ""
                text: izhodi.stanjeBesedilo; color: koren.paleta.medlo; font.pixelSize: koren.px(12)
                Accessible.role: Accessible.StaticText
            }
        }
    }

    Datoteke {
        id: datoteke
        zamegljeno: zamegljeno
        x: medijski.x; y: medijski.y + medijski.height + koren.rob * 0.6
        width: medijski.width; height: koren.height - koren.robSpodaj - y - koren.rob
    }

    Programi {
        id: programi
        objectName: "panelProgrami"
        zamegljeno: zamegljeno
        x: medijski.x + medijski.width + koren.rob; y: koren.vrhPanelov
        width: koren.width - koren.robDesno - x - koren.rob; height: koren.height - koren.robSpodaj - y - koren.rob
    }

    // vstop: paneli prihajajo drug za drugim
    Component.onCompleted: {
        if (koren.gibanje) {
            var paneli = [medijski, datoteke, programi]
            for (var i = 0; i < paneli.length; i++) { paneli[i].opacity = 0; paneli[i].scale = 0.97 }
            vstop.start()
        }
        koren.zahtevajZacetek()
        osveziLink()
    }
    // Zacetni podatki (mape, ozadje, jezik, platforma). Ce odgovora ni bilo (Safeer OS zamrznjen ali se se zaganja), jih
    // namizje zahteva znova ob naslednji povezavi (dogodek »osStanje«); po prvem uspehu nic vec. Na poti je obicajno en klic; ce sta dva, steje prvi uspeh.
    function naloziOstalo() {
        programi.nalozi()
        koren.klic("lupaUcenje", [], function (p) { zadetki.izbire = (p && p.izbire) || [] })
    }
    property bool zacetekUspel: false
    property bool zacetekVTeku: false
    function zahtevajZacetek() {
        if (koren.zacetekUspel || koren.zacetekVTeku) return
        koren.zacetekVTeku = true      // pred klicem: odgovor ali prekinitev lahko pride ze znotraj njega
        koren.klic("zacetek", [], function (z) {
            if (koren.zacetekUspel) return      // drugi klic (stanje varuha pred prvo povezavo sprosti zastavico)
            koren.zacetekUspel = true
            koren.naloziOstalo()
            z = z || {}
            koren.nastaviJezik(z.jezik)
            if (z.platforma) koren.platforma = z.platforma
            koren.vOknu = !!z.vOknu
            // Dock, ki ga Safeer OS ureja (Plank na X11, priljubljeni GNOME): brez njega »Prilagodi dock« ni v meniju.
            koren.dockNaVoljo = !!z.dock
            koren.agentNaVoljo = !!(z.agent && z.agent.na_voljo)
            koren.dom = (z.mape && z.mape[0] && z.mape[0].pot) || ""
            koren.ozadjeUrl = z.ozadje || ""
            if (z.videz) koren.uporabiVidez(z.videz)
            datoteke.zacni(z.mape || [])
            // Spletne aplikacije (shranjene v Safeer OS) in mapa Prenosi (GitHub v »Namesti programe …«).
            programi.spletne = Array.isArray(z.spletne) ? z.spletne : []
            programi.mapaPrenosov = ((z.mape || []).filter(function (m) { return m.vrsta === "DOWNLOAD" })[0] || {}).pot || ""
            if (koren.platforma === "linux") koren.klic("povezava", ["brez"], function (p) { koren.linkStanje = p || null })
            koren.naloziPriljubljeno()
            programi.naloziOblak()
            // Stevilo neprebranih po izrisu (kanali Sporocil se nalozijo, ko je namizje mirno - safeer_os._ob_namizju).
            koren.pozneje(3000, koren.osveziSporocila)
            // Nova namestitev: vodnik ob prvem zagonu (jezik, racuni, Scit, Safeer Link) v oknu Nastavitve - prej ga je
            // pokazalo samo staro glavno okno, uporabnik namizja ga ni videl (popis 3.1, 18. 10. 2026).
            if (z.vodnik && koren.platforma === "linux") koren.klic("odpriRazdelek", ["vodnik"])
        }, function () {
            koren.zacetekVTeku = false
            if (koren.zacetekUspel) return      // drugi klic ne sme odstraniti map
            datoteke.zacni([]); koren.obvesti(koren.t("niUspelo"))
            koren.naloziOstalo()
        })
    }
    // Safeer Link se ob zagonu sele poveze: stevilo naprav osvezimo na 20 s.
    property var naprave: []
    // Stanje povezave (povezava -> safeer_os.stanje_povezave): nepovezan racunalnik s Safeer Controlom dobi »Poveži se v
    // Safeer Link« in klik odpre prijavno okno Controla (kot gumb Link na delovni povrsini); sicer razdelek Naprave.
    property var linkStanje: null
    function linkNepovezan() { return !!linkStanje && !!linkStanje.control && linkStanje.stanje !== "povezan" }
    function linkKlik() {
        if (linkNepovezan()) koren.klic("prijava", [], function (ok) { if (ok === false) koren.obvesti(koren.t("brezControla")); koren.pozneje(8000, koren.osveziLink) })
        else koren.klic("odpriRazdelek", ["naprave"])
    }
    // »brez«: namizje Hubov v omrezju ne kaze - prej je vsak klic (na 20 s) nepovezanega racunalnika 1,5 s iskal Hube
    // po mDNS (nova nit in vticnice, poizvedbe v omrezju; meritev 19. 10. 2026: odgovor do 2,3 s).
    function osveziLink() {
        klicZadnji("napraveNamizja", [], function (n) { koren.naprave = n || []; koren.napravVLinku = koren.naprave.length })
        if (platforma === "linux") klicZadnji("povezava", ["brez"], function (p) { koren.linkStanje = p || null })
    }
    Timer { interval: 20000; running: true; repeat: true; onTriggered: koren.osveziLink() }
    SequentialAnimation {
        id: vstop
        PauseAnimation { duration: 120 }
        ParallelAnimation {
            NumberAnimation { target: medijski; property: "opacity"; to: 1; duration: 380; easing.type: Easing.OutCubic }
            NumberAnimation { target: medijski; property: "scale"; to: 1; duration: 380; easing.type: Easing.OutCubic }
            SequentialAnimation {
                PauseAnimation { duration: 90 }
                ParallelAnimation {
                    NumberAnimation { target: datoteke; property: "opacity"; to: 1; duration: 380; easing.type: Easing.OutCubic }
                    NumberAnimation { target: datoteke; property: "scale"; to: 1; duration: 380; easing.type: Easing.OutCubic }
                }
            }
            SequentialAnimation {
                PauseAnimation { duration: 180 }
                ParallelAnimation {
                    NumberAnimation { target: programi; property: "opacity"; to: 1; duration: 380; easing.type: Easing.OutCubic }
                    NumberAnimation { target: programi; property: "scale"; to: 1; duration: 380; easing.type: Easing.OutCubic }
                }
            }
        }
    }

    // ------------------------------------------------------------------ prilagodi namizje (desni klik na ozadje)
    MouseArea {
        anchors.fill: parent
        z: -1
        acceptedButtons: Qt.RightButton
        onClicked: function (m) { meniNamizja.popup() }
    }
    // Kot meni plosc na delovni povrsini: Prilagodi namizje, Prilagodi dock … (Plank), tema sistema.
    Meni {
        id: meniNamizja
        objectName: "meniNamizja"
        MeniVnos { text: koren.t("prilagodi"); onTriggered: prilagodi.odpri() }
        MeniVnos { text: koren.t("prilagodiDock"); visible: koren.platforma === "linux" && koren.dockNaVoljo; onTriggered: programi.urediDock() }
        MeniVnos { text: koren.t("temaSistema"); onTriggered: koren.klic("odpriRazdelek", ["nastavitve"]) }
        MeniVnos {
            objectName: "meniLupa"
            visible: koren.platforma === "linux"; checkable: true; checked: koren.lupaZlozljiva
            text: koren.t("lupaZlozena")
            onTriggered: koren.klic("priljubljenoNastavi", ["lupa", koren.lupaZlozljiva ? "razsirjena" : "zlozena"], function (p) { koren.nastaviPriljubljeno(p) })
        }
    }
    Prilagodi { id: prilagodi; objectName: "prilagodi"; z: 30; anchors.fill: parent }

    // ------------------------------------------------------------------ obvestilo spodaj (z dejanjem, npr. Razveljavi)
    Rectangle {
        id: obvestilo
        z: 20
        property var ob: null
        anchors.horizontalCenter: parent.horizontalCenter
        y: koren.height - koren.robSpodaj - 70 - (height - 40)     // daljse besedilo raste navzgor
        height: Math.max(40, napisObv.height + 20); radius: 20; width: vrsticaObv.width + 30
        color: koren.plosca(0.94); border.color: koren.crta(0.14)
        opacity: 0; visible: opacity > 0
        Behavior on opacity { enabled: koren.gibanje; NumberAnimation { duration: 200 } }
        function pokazi(b, dejanje, ob) {
            napisObv.text = b; gumbObv.besedilo = dejanje || ""; obvestilo.ob = ob || null
            skrijObv.interval = Math.min(30000, Math.max(dejanje ? 12000 : 6000, String(b).length * 60))
            opacity = 1; skrijObv.restart()
        }
        // Enkrat, tudi ob dvojnem kliku med bledenjem; obvestilo, ki ga pokaze samo dejanje (npr. »ni uspelo«), ostane vidno.
        function izvedi() { var d = ob; ob = null; opacity = 0; if (d) d() }
        Row {
            id: vrsticaObv; anchors.centerIn: parent; spacing: 14
            Text { id: napisObv; objectName: "napisObvestila"; textFormat: Text.PlainText; color: koren.paleta.besedilo; font.pixelSize: koren.px(13); anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, koren.width * 0.6); wrapMode: Text.Wrap; maximumLineCount: 8; elide: Text.ElideRight }
            Gumb { id: gumbObv; visible: besedilo !== ""; onKlik: obvestilo.izvedi() }
        }
        Timer { id: skrijObv; interval: 6000; onTriggered: obvestilo.opacity = 0 }
    }

    // ------------------------------------------------------------------ Safeer OS se znova zaganja
    // Lupina namizja tece v svojem procesu (core/lupina_proces.py): ce se Safeer OS sesuje ali zamrzne, namizje ostane in
    // varuh (core/varuh_procesov.py) ga zazene znova. Do takrat to obvestilo (dogodek »osStanje«); ozadje, ura in programi
    // sistema delajo naprej. Ko je Safeer OS spet tu (ponovno), se pripomocki, ki ga rabijo, osvezijo.
    property string osStanje: ""
    Connections {
        target: Most
        function onDogodek(vrsta, podatki) {
            if (vrsta !== "osStanje") return
            var p = null
            try { p = JSON.parse(podatki) } catch (e) {}
            if (!p) return
            koren.osStanje = String(p.stanje || "")
            // Izgubljena povezava (ne prvo cakanje nanjo): poslani klici so odgovorjeni ali izgubljeni.
            if (koren.osStanje !== "" && koren.osStanje !== "zaganja") koren.zacetekVTeku = false
            if (koren.osStanje === "") koren.zahtevajZacetek()
            if (p.ponovno && koren.osStanje === "") {
                programi.osveziTiho(); koren.osveziMedij(); koren.osveziLink(); koren.osveziSporocila()
                koren.klic("videzNamizja", [], function (v) { koren.uporabiVidez(v) })
            }
        }
    }
    Rectangle {
        id: stanjeOs
        objectName: "stanjeOs"
        z: 25
        visible: koren.osStanje !== ""
        anchors.horizontalCenter: parent.horizontalCenter
        y: koren.height - koren.robSpodaj - koren.px(124)
        height: Math.max(koren.px(40), vrsticaStanja.height + koren.px(12)); radius: height / 2
        width: vrsticaStanja.width + koren.px(32)
        color: koren.plosca(0.96)
        border.color: koren.osStanje === "obupal" ? koren.paleta.opozorilo : koren.crta(0.2)
        Accessible.role: Accessible.AlertMessage
        Accessible.name: napisStanja.text
        Row {
            id: vrsticaStanja; anchors.centerIn: parent; spacing: koren.px(14)
            Text {
                textFormat: Text.PlainText
                id: napisStanja
                anchors.verticalCenter: parent.verticalCenter
                color: koren.paleta.besedilo; font.pixelSize: koren.px(13)
                text: koren.osStanje === "obupal" ? koren.t("osUstavljen")
                    : koren.osStanje === "pomnilnik" ? koren.t("osCakaPomnilnik")
                    : koren.osStanje === "zaganja" ? koren.t("osSeZaganja") : koren.t("osSeZnovaZaganja")
            }
            Gumb {
                objectName: "osZazeniZnova"
                visible: koren.osStanje === "obupal"
                anchors.verticalCenter: parent.verticalCenter
                besedilo: koren.t("osZazeniZnova")
                onKlik: koren.klic("varuhZnova", [])
            }
        }
    }
}
