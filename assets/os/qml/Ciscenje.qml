// Ciscenje v »O tem racunalniku« (lastnik, 24. 12. 2026): predpomnilniki, Smeti, stari prenosi in podvojene datoteke.
// Vse preveri in izvede core/os_ciscenje.py; brez klika ne beremo in ne brisemo nicesar.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ColumnLayout {
    id: cis
    objectName: "ciscenje"
    signal odpriMapo(string pot)
    property var p: null                  // odgovor ciscenjePregled
    property var d: null                  // odgovor ciscenjePodvojene
    property var izbrane: ({})            // oznaka skupine -> true
    property var zaSmeti: ({})            // pot -> true
    property bool berem: false
    property bool iscem: false
    property int zahteva: 0
    Layout.fillWidth: true; spacing: 6

    function preglej() {
        berem = true; izbrane = ({})
        koren.klic("ciscenjePregled", [], function (r) { cis.berem = false; cis.p = r },
                   function () { cis.berem = false; koren.obvesti(koren.t("niUspelo")) })
    }
    function pocisti() {
        var oznake = Object.keys(izbrane)
        if (!oznake.length) return
        koren.klic("ciscenjePocisti", [oznake], function (r) {
            if (!r || r.potrjeno === false) return
            koren.obvesti(koren.t(r.ostalo ? "cisSproscenoDelno" : "cisSprosceno", {
                velikost: koren.velikost(r.sproscenih) || "0 B",
                ostanek: r.ostaloBajtov ? " (" + koren.velikost(r.ostaloBajtov) + ")" : "" }))
            cis.preglej()
        }, function () { koren.obvesti(koren.t("niUspelo")) })
    }
    function isci() {
        var st = ++zahteva
        iscem = true; d = null; zaSmeti = ({})
        koren.klic("ciscenjePodvojene", [], function (r) { if (st === cis.zahteva) { cis.iscem = false; cis.d = r } },
                   function () { if (st === cis.zahteva) { cis.iscem = false; koren.obvesti(koren.t("niUspelo")) } })
    }
    function preklici() { ++zahteva; iscem = false; koren.klic("ciscenjePreklici", []) }
    function preklopi(slovar, kljuc, da) {
        var n = Object.assign({}, slovar)
        if (da) n[kljuc] = true; else delete n[kljuc]
        return n
    }
    // V vsaki skupini mora ostati vsaj en neoznacen izvod.
    function smeOznaciti(skupina, pot) { return skupina.poti.some(function (x) { return x !== pot && !cis.zaSmeti[x] }) }
    function vSmeti() {
        var poti = Object.keys(zaSmeti)
        if (!poti.length) return
        koren.klic("ciscenjePodvojeneSmeti", [poti], function (r) {
            var n = r && r.narejeno ? r.narejeno.length : 0
            koren.obvesti(koren.t(r && r.ok ? "cisVSmeteh" : "cisNiVse", { n: n }))
            cis.isci()
        }, function () { koren.obvesti(koren.t("niUspelo")) })
    }

    function imena(seznam) { return (seznam || []).map(function (z) { return z.ime || koren.t("cisSlicice") }).join(", ") }

    component Izbira: CheckBox {
        id: izbira
        Layout.fillWidth: true; spacing: 8; opacity: enabled ? 1 : 0.55
        indicator: Rectangle {
            implicitWidth: 18; implicitHeight: 18; y: (izbira.height - height) / 2; radius: 4
            color: izbira.checked ? koren.paleta.poudarek : "transparent"
            border.width: izbira.visualFocus ? 2 : 1; border.color: izbira.visualFocus ? koren.paleta.fokus : koren.crta(0.4)
            Text { textFormat: Text.PlainText; anchors.centerIn: parent; text: "✓"; visible: izbira.checked; color: koren.paleta.poudarekTemna; font.pixelSize: koren.px(12); font.bold: true }
        }
        contentItem: Text { textFormat: Text.PlainText; leftPadding: izbira.indicator.width + izbira.spacing; text: izbira.text; color: koren.paleta.besedilo
                            font.pixelSize: koren.px(12); wrapMode: Text.WrapAnywhere; verticalAlignment: Text.AlignVCenter }
    }
    component Opis: Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true; wrapMode: Text.Wrap; color: koren.paleta.medlo; font.pixelSize: koren.px(11)
        Accessible.role: Accessible.StaticText; Accessible.name: text
    }
    component Naslov: Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true; Layout.topMargin: koren.px(10)
        color: Qt.darker(koren.paleta.medlo, 1.15); font.pixelSize: koren.px(10); font.letterSpacing: 1
        Accessible.role: Accessible.Heading; Accessible.name: text
    }

    Naslov { text: koren.t("cisNaslov").toUpperCase() }
    RowLayout {
        Layout.fillWidth: true; spacing: 8
        Opis { text: koren.t("cisOpis", { ur: cis.p ? cis.p.ur : 68 }) }
        Gumb { objectName: "cisPreglej"; besedilo: koren.t("cisPreglej"); visible: !cis.berem; onKlik: cis.preglej() }
    }
    Opis { visible: cis.berem; text: koren.t("nalagam") }
    Opis { visible: !!cis.p && cis.p.popolno !== false && !cis.p.skupine.length; text: koren.t("cisNic") }
    Opis { visible: !!cis.p && cis.p.popolno === false; text: koren.t("cisDelno") }
    Opis { objectName: "cisZaprto"; readonly property string n: cis.imena(cis.p && cis.p.zaprto)
           visible: n !== ""; text: koren.t("cisZaprto", { n: n }) }
    Opis { objectName: "cisPriklopljeno"; readonly property string n: cis.imena(cis.p && cis.p.priklopljeno)
           visible: n !== ""; text: koren.t("cisPriklopljeno", { n: n }) }
    Repeater {
        model: cis.p ? cis.p.skupine : []
        delegate: Izbira {
            required property var modelData
            enabled: cis.p.lahko && !modelData.tece
            checked: !!cis.izbrane[modelData.id]
            text: (modelData.ime || koren.t("cisSlicice")) + " · " + koren.velikost(modelData.velikost)
                  + (modelData.tece ? " · " + koren.t("cisTece") : "")
            onToggled: cis.izbrane = cis.preklopi(cis.izbrane, modelData.id, checked)
        }
    }
    Gumb { objectName: "cisPocisti"; visible: Object.keys(cis.izbrane).length > 0; besedilo: koren.t("cisPocisti"); onKlik: cis.pocisti() }
    RowLayout {
        visible: !!cis.p && cis.p.smeti > 0; Layout.fillWidth: true; spacing: 8
        Opis { text: koren.t("smeti") + " · " + (cis.p ? koren.velikost(cis.p.smeti) : "") }
        Gumb { objectName: "cisIzprazni"; besedilo: koren.t("izprazni"); onKlik: koren.izprazniSmeti(function () { cis.preglej() }) }
    }
    RowLayout {
        visible: !!cis.p && cis.p.prenosi.stevilo > 0; Layout.fillWidth: true; spacing: 8
        Opis { text: cis.p ? koren.t("cisStari", { n: cis.p.prenosi.stevilo, dni: cis.p.prenosi.dni, velikost: koren.velikost(cis.p.prenosi.velikost) || "0 B" }) : "" }
        Gumb { besedilo: koren.t("cisOdpriMapo"); onKlik: cis.odpriMapo(cis.p.prenosi.pot) }
    }

    Naslov { text: koren.t("cisPodvojene").toUpperCase() }
    RowLayout {
        Layout.fillWidth: true; spacing: 8
        Opis { text: cis.iscem ? koren.t("cisIscem") : koren.t("cisPodvojeneOpis") }
        Gumb { objectName: "cisIsci"; visible: !cis.iscem; besedilo: koren.t("cisIsci"); onKlik: cis.isci() }
        Gumb { visible: cis.iscem; besedilo: koren.t("preklici"); onKlik: cis.preklici() }
    }
    Opis { visible: !!cis.d && !cis.d.skupine.length; text: koren.t("cisNiPodvojenih") }
    Opis { visible: !!cis.d && !cis.d.popolno; text: koren.t("cisDelno") }
    Repeater {
        model: cis.d ? cis.d.skupine : []
        delegate: ColumnLayout {
            id: skupina
            required property var modelData
            Layout.fillWidth: true; spacing: 2
            Opis { Layout.topMargin: 6; text: skupina.modelData.poti.length + " × " + koren.velikost(skupina.modelData.velikost) }
            Repeater {
                model: skupina.modelData.poti
                delegate: Izbira {
                    required property string modelData
                    text: koren.kratkaPot(modelData)
                    checked: !!cis.zaSmeti[modelData]
                    enabled: checked || cis.smeOznaciti(skupina.modelData, modelData)
                    onToggled: cis.zaSmeti = cis.preklopi(cis.zaSmeti, modelData, checked)
                }
            }
        }
    }
    Gumb { objectName: "cisVSmeti"; visible: Object.keys(cis.zaSmeti).length > 0
           besedilo: koren.t("cisVSmeti", { n: Object.keys(cis.zaSmeti).length }); onKlik: cis.vSmeti() }
}
