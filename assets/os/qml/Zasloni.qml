// Zasloni (Safeer Link Spaces) na namizju Safeer OS: stalen, viden del namizja (cip ob »Safeer Link«), brez bližnjice.
// Seznam zaslonov povezanih naprav iz mostu »prostori«; klik odpre zaslon naprave (»prostorOdpri«, zrcaljenje).
import QtQuick

Rectangle {
    id: zasloni
    objectName: "zasloni"
    property var prostori: []
    property bool povezan: false
    property bool podaljsanNalozen: false
    property bool podaljsanAktiven: false
    property var razp: ({ vec: false, nacin: "en_zaslon" })
    visible: false
    width: Math.min(koren.px(420), koren.width - 2 * koren.rob)
    height: Math.min(vsebina.implicitHeight + 28, koren.height - y - koren.rob)
    radius: 16
    color: koren.plosca(Math.max(0.96, koren.prosojnostPlosc))
    border.width: 1; border.color: koren.crta(0.12)
    Accessible.role: Accessible.Pane
    Accessible.name: koren.t("zasloniNaslov")

    function odpri() { visible = true; osvezi(); forceActiveFocus() }
    function zapri() { visible = false }
    function preklopi() { if (visible) zapri(); else odpri() }
    function osvezi() {
        koren.klic("prostori", [visible], function (r) {
            zasloni.povezan = !!(r && r.ok)
            zasloni.prostori = (r && r.prostori) || []
        })
        koren.klic("zaslonRazporeditev", ["stanje"], function (r) { if (r && r.ok) zasloni.razp = r })
        koren.klic("navideznZaslon", ["stanje"], function (r) {
            zasloni.podaljsanNalozen = !!(r && r.nalozen)
            zasloni.podaljsanAktiven = !!(r && r.aktiven)
        })
    }
    function podaljsajNa(id) {
        koren.klic("navideznZaslon", ["vklop", id], function (r) {
            if (!r || !r.ok) { koren.obvesti(koren.t("zasloniPodaljsajNiUspelo") + (r && r.koda ? " (" + r.koda + ")" : "")); return }
            koren.klic("prostorOdpri", [id, "zrcaljenje"], function (r2) {
                if (r2 && r2.ok === false) koren.obvesti(koren.t("zasloniNiUspelo") + (r2.koda ? " (" + r2.koda + ")" : "")); else zasloni.zapri()
                zasloni.osvezi()
            })
        }, function () { koren.obvesti(koren.t("zasloniPodaljsajNiUspelo")) })
    }
    function razporedi(nacin) {
        koren.klic("zaslonRazporeditev", ["nastavi", nacin], function (r) {
            if (!r || !r.ok) koren.obvesti(koren.t("zasloniRazpNiUspela")); else zasloni.razp = r
        }, function () { koren.obvesti(koren.t("zasloniRazpNiUspela")) })
    }
    function deli(nacin, id, ime) {
        koren.klic("zaslonDeli", [nacin, id, ime], function (r) {
            if (!r || !r.ok) { koren.obvesti(koren.t("zasloniPodaljsajNiUspelo") + (r && r.koda ? " (" + r.koda + ")" : "") + (r && r.sporocilo ? ": " + r.sporocilo : "")); return }
            zasloni.zapri()
        }, function () { koren.obvesti(koren.t("zasloniPodaljsajNiUspelo")) })
    }
    function podaljsaj() {
        koren.klic("navideznZaslon", [zasloni.podaljsanAktiven ? "izklop" : "vklop"], function (r) {
            if (!r || !r.ok) koren.obvesti(koren.t("zasloniPodaljsajNiUspelo"))
            zasloni.osvezi()
        }, function () { koren.obvesti(koren.t("zasloniPodaljsajNiUspelo")) })
    }
    Timer { interval: 5000; repeat: true; running: zasloni.visible; onTriggered: zasloni.osvezi() }
    Keys.onEscapePressed: zasloni.zapri()

    Column {
        id: vsebina
        x: 14; y: 14; width: parent.width - 28; spacing: 8
        Text { text: koren.t("zasloniNaslov"); color: koren.paleta.besedilo; font.pixelSize: koren.px(15); font.bold: true }
        // Dva fizicna zaslona (HDMI): prvi je glavni, uporabnik izbere podvojen ali razsirjen drugi zaslon (kot Win+P).
        Column {
            visible: zasloni.razp.vec; width: parent.width; spacing: 6
            Text { text: koren.t("zasloniFizicni"); color: koren.paleta.medlo; font.pixelSize: koren.px(12) }
            Row {
                spacing: 6
                Cip { objectName: "gumbRazpPodvojeno"; besedilo: koren.t("zasloniPodvoji") + (zasloni.razp.nacin === "podvojeno" ? " ✓" : ""); onKlik: zasloni.razporedi("podvojeno") }
                Cip { objectName: "gumbRazpRazsirjeno"; besedilo: koren.t("zasloniPodaljsajNa") + (zasloni.razp.nacin === "razsirjeno" ? " ✓" : ""); onKlik: zasloni.razporedi("razsirjeno") }
                Cip { objectName: "gumbRazpSamoPrvi"; besedilo: koren.t("zasloniSamoPrvi") + (zasloni.razp.nacin === "samo_prvi" ? " ✓" : ""); onKlik: zasloni.razporedi("samo_prvi") }
            }
        }
        Cip { objectName: "gumbPodaljsaj"; visible: zasloni.podaljsanNalozen
              besedilo: koren.t(zasloni.podaljsanAktiven ? "zasloniPodaljsajIzklop" : "zasloniPodaljsaj")
              onKlik: zasloni.podaljsaj() }
        Text { visible: zasloni.prostori.length === 0; width: parent.width; wrapMode: Text.WordWrap
               text: koren.t("zasloniPrazno"); color: koren.paleta.medlo; font.pixelSize: koren.px(12) }
        Repeater {
            model: zasloni.prostori
            delegate: Rectangle {
                objectName: "zaslon_" + modelData.id
                width: vsebina.width; height: koren.px(40); radius: 10
                color: ma.containsMouse || activeFocus ? koren.prekriv(0.16) : koren.prekriv(0.07)
                border.width: activeFocus ? 2 : 0; border.color: koren.paleta.fokus
                activeFocusOnTab: true
                opacity: modelData.povezana ? 1 : 0.55
                Accessible.role: Accessible.Button
                Accessible.name: modelData.ime + (modelData.povezana ? "" : " · " + koren.t("zasloniBrezPovezave"))
                function odpri(nacin) {
                    if (!modelData.povezana) return
                    koren.klic("prostorOdpri", [modelData.id, nacin || "zrcaljenje"], function (r) {
                        if (r && r.ok === false) koren.obvesti(koren.t("zasloniNiUspelo") + (r.koda ? " (" + r.koda + ")" : "")); else zasloni.zapri()
                    }, function () { koren.obvesti(koren.t("zasloniNiUspelo")) })
                }
                Keys.onReturnPressed: odpri(); Keys.onEnterPressed: odpri(); Keys.onSpacePressed: odpri()
                readonly property bool imaNamizje: (modelData.nacini || []).indexOf("namizni") >= 0
                Row {
                    anchors.verticalCenter: parent.verticalCenter; x: 12; spacing: 8
                    Rectangle { width: 8; height: 8; radius: 4; anchors.verticalCenter: parent.verticalCenter
                                color: modelData.povezana ? koren.paleta.poudarek : koren.paleta.medlo }
                    Text { text: modelData.ime; color: koren.paleta.besedilo; font.pixelSize: koren.px(13)
                           elide: Text.ElideRight; width: vsebina.width - 50 - (imaNamizje ? koren.px(96) : 0) - (zasloni.podaljsanNalozen ? koren.px(96) : 0) - koren.px(96) }
                }
                MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: parent.odpri() }
                // Naprava, ki zna namizni nacin (kot »razsirjen zaslon« pri Any Display): drugi cip odpre njeno namizje.
                // Izbira nacina: podvojen (zrcaljen) zaslon ali razsirjen (navidezni monitor) - uporabnik izbere sam.
                Cip {
                    objectName: "gumbPodvoji_" + modelData.id
                    visible: modelData.povezana
                    anchors.right: parent.right; anchors.rightMargin: 8 + (imaNamizje ? koren.px(96) : 0)
                    anchors.verticalCenter: parent.verticalCenter
                    besedilo: koren.t("zasloniPodvoji")
                    onKlik: zasloni.deli("podvoji", modelData.id, modelData.ime)
                }
                Cip {
                    objectName: "gumbPodaljsajNa_" + modelData.id
                    visible: modelData.povezana && modelData.nacin !== "racunalnik"
                    anchors.right: parent.right; anchors.rightMargin: 8 + (imaNamizje ? koren.px(96) : 0) + koren.px(96)
                    anchors.verticalCenter: parent.verticalCenter
                    besedilo: koren.t("zasloniPodaljsajNa")
                    onKlik: zasloni.deli("razsiri", modelData.id, modelData.ime)
                }
                Cip {
                    visible: imaNamizje
                    anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
                    besedilo: koren.t("zasloniNamizje")
                    onKlik: parent.odpri("namizni")
                }
            }
        }
    }
}
