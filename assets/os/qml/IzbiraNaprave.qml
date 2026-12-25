// Izbira naprave za panel (Programi ali Datoteke): privzeto ta racunalnik, sicer katerakoli naprava v Safeer Linku,
// ki to zna (zmoznost: "programi" ali "datoteke"). Ob izbiri se sprozi izbrana(id, ime).
import QtQuick
import QtQuick.Controls.Basic

ComboBox {
    id: izbira
    property string zmoznost: "programi"
    property var naprave: []
    signal izbrana(string id, string ime)
    readonly property var moznosti: [{ id: "", ime: koren.t("taRacunalnik") }].concat(
        naprave.filter(function (n) { return !!n[zmoznost] }).map(function (n) { return { id: n[zmoznost], ime: n.ime } }))
    model: moznosti
    textRole: "ime"
    implicitWidth: koren.px(190); implicitHeight: koren.px(32)
    font.pixelSize: koren.px(12)
    onActivated: function (i) { izbira.izbrana(moznosti[i].id, moznosti[i].ime) }
    // Izbira od drugod (zadetek »naprava« v iskanju): ista pot kot rocna izbira.
    function izberiId(id) {
        for (var i = 0; i < moznosti.length; i++)
            if (moznosti[i].id === id) { currentIndex = i; izbira.izbrana(moznosti[i].id, moznosti[i].ime); return true }
        return false
    }
    background: Rectangle {
        radius: 16; color: izbira.hovered ? koren.prekriv(0.14) : koren.prekriv(0.08)
        border.color: izbira.currentIndex > 0 ? koren.paleta.poudarek : koren.crta(0.14)
        Behavior on color { enabled: koren.gibanje; ColorAnimation { duration: 120 } }
    }
    contentItem: Row {
        leftPadding: 12; spacing: 8
        Rectangle { width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter
                    color: izbira.currentIndex > 0 ? koren.paleta.poudarek : koren.paleta.medlo }
        Text { text: izbira.displayText; textFormat: Text.PlainText; color: koren.paleta.besedilo; font: izbira.font; elide: Text.ElideRight
               width: izbira.width - 50; anchors.verticalCenter: parent.verticalCenter }
    }
    indicator: Text { textFormat: Text.PlainText; text: "▾"; color: koren.paleta.medlo; x: izbira.width - 22; anchors.verticalCenter: parent.verticalCenter }
    delegate: ItemDelegate {
        width: izbira.width
        contentItem: Text { text: modelData.ime; textFormat: Text.PlainText; color: koren.paleta.besedilo; font.pixelSize: koren.px(12); elide: Text.ElideRight }
        background: Rectangle { radius: 8; color: parent.highlighted ? koren.poudarekA(0.22) : "transparent" }
        highlighted: izbira.highlightedIndex === index
    }
    popup.background: Rectangle { radius: 12; color: koren.paleta.vnos; border.color: koren.crta(0.14) }
}
