// »Shrani na drugo napravo …« (skupni prostor, zakon solidarnosti): datoteko shrani naprava v Safeer Linku z najvec
// prostora; izvirnik izbrise sele uporabnik, ko vidi, kje je preverjena kopija. Isti potek kot shraniNaNapravo v
// delovna.js: shraniNaNapravo -> shrambaStanje (vsakih 1,5 s) -> Obdrzi oboje / Izbrisi izvirnik.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Okno {
    id: okno
    objectName: "shraniNaNapravo"
    width: Math.min(480, parent ? parent.width - 24 : 480)
    closePolicy: Popup.CloseOnEscape
    property string id_: ""
    property string ime: ""
    property string naslov: ""
    property string besedilo: ""
    property string vprasanje: ""
    property bool kopija: false
    property var zamenjave: ({})
    // Vsak klic si zapomni rod: odgovor za prejsnjo datoteko ali po zaprtju ne sme spremeniti novega okna (tudi »Izbrisi
    // izvirnik« bi se nanasal na drugo opravilo). Kot PretvoriZaTv.qml.
    property int rod: 0
    property int napak: 0         // zaporedna vprasanja brez odgovora: prenos tece naprej, okno obupa sele po tretjem
    signal izbrisano()
    function zacni(e) {
        id_ = ""; ime = e.ime; kopija = false; vprasanje = ""
        naslov = koren.t("shraniNaNapravo").replace(/\s…$/, "")
        besedilo = koren.t("shrPripravljam", { ime: e.ime })
        casovnik.stop(); napak = 0; rod += 1; var g = rod
        open(); zapri.forceActiveFocus()
        koren.klic("shraniNaNapravo", [e.pot], function (r) {
            if (g !== okno.rod) return
            if (!r || !r.ok) { okno.napaka(r); return }
            okno.id_ = r.id; okno.pokazi(r)
        }, function () { if (g === okno.rod) okno.napaka(null) })
    }
    function koncaj(s) { besedilo = s; vprasanje = ""; kopija = false; casovnik.stop(); Qt.callLater(function () { zapri.forceActiveFocus() }) }
    function napaka(r) {
        var k = (r && (r.napaka || r.koda)) || "napaka"
        koncaj(k === "ni_naprave" ? koren.t("shrNiNaprave") : k === "spremenjena" ? koren.t("shrSpremenjena") : koren.t("shrNapaka", { koda: k }))
    }
    function pokazi(r) {
        // Android pove pot kot "Download/Safeer Shramba/ime": uporabnik pozna mapo Prenosi.
        var kje = String(r.kje || "").replace(/^Download\//, koren.t("shrPrenosi") + " › ").replace(/\//g, " › ")
        zamenjave = { ime: r.ime || ime, naprava: r.naprava || "", kje: kje, velikost: koren.velikost(r.velikost),
              odst: r.velikost ? Math.floor(100 * (r.preneseno || 0) / r.velikost) : 0 }
        if (r.stanje === "pripravljam") besedilo = koren.t("shrPripravljam", zamenjave)
        else if (r.stanje === "prenasam") besedilo = koren.t("shrPrenasam", zamenjave)
        else if (r.stanje === "kopija") {
            naslov = koren.t("shrKopijaNaslov"); besedilo = koren.t("shrKopija", zamenjave); vprasanje = koren.t("shrVprasaj", zamenjave)
            okno.contentItem.forceActiveFocus()     // fokus ne sme ostati na gumbu Zapri, ki se skrije
            kopija = true; obdrzi.forceActiveFocus(); return
        } else if (r.stanje === "napaka") { napaka(r); return }
        casovnik.restart()
    }
    onClosed: { casovnik.stop(); rod += 1 }
    function izbrisi() {
        var g = rod
        koren.klic("shrambaIzbrisi", [id_], function (x) {
            if (x && x.ok) okno.izbrisano()     // tudi po zaprtju okna: seznam ne sme kazati izbrisanega izvirnika
            if (g !== okno.rod) return
            if (!x || !x.ok) okno.napaka(x); else okno.koncaj(koren.t("shrIzbrisano", okno.zamenjave))
        }, function () { if (g === okno.rod) okno.napaka(null) })
    }
    function klic(metoda, ok, brezOdgovora) {
        var g = rod
        koren.klic(metoda, [id_], function (r) { if (g === okno.rod) ok(r) },
                   function () { if (g === okno.rod) { if (brezOdgovora) brezOdgovora(); else okno.napaka(null) } })
    }
    Timer {
        id: casovnik; interval: 1500
        onTriggered: okno.klic("shrambaStanje", function (r) { if (r && r.ok) { okno.napak = 0; okno.pokazi(r) } else okno.napaka(r) },
                               function () { if (++okno.napak < 3) casovnik.restart(); else okno.napaka(null) })
    }
    ColumnLayout {
        anchors.fill: parent; spacing: 10
        Text { textFormat: Text.PlainText; text: okno.naslov; color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        Text { textFormat: Text.PlainText; objectName: "shrBesedilo"; text: okno.besedilo; color: koren.paleta.besedilo; font.pixelSize: koren.px(13); Layout.fillWidth: true; wrapMode: Text.WordWrap
               Accessible.role: Accessible.StaticText; Accessible.name: text }
        Text { textFormat: Text.PlainText; visible: okno.vprasanje !== ""; text: okno.vprasanje; color: koren.paleta.besedilo; font.pixelSize: koren.px(13); font.bold: true
               Layout.fillWidth: true; wrapMode: Text.WordWrap }
        RowLayout {
            Layout.alignment: Qt.AlignRight; spacing: 8
            Gumb {
                id: obdrzi; visible: okno.kopija; besedilo: koren.t("shrObdrzi")
                onKlik: okno.klic("shrambaObdrzi", function (x) {
                    if (!x || !x.ok) okno.napaka(x); else okno.koncaj(koren.t("shrObdrzano", okno.zamenjave))
                })
            }
            Gumb {
                visible: okno.kopija; besedilo: koren.t("shrIzbrisi"); poudarjen: true
                onKlik: okno.izbrisi()
            }
            Gumb { id: zapri; visible: !okno.kopija; besedilo: koren.t("shrZapri"); onKlik: okno.close() }
        }
    }
}
