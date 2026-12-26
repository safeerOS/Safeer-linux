// Preizkus: brez spremembe naprav se meni baterije ne gradi znova. Zazeni: node test_applet_porabe.js <applet.js>
const fs = require('fs'), vm = require('vm');
function stub() {
    const t = function () {};
    return new Proxy(t, {get: (o, k) => k === Symbol.toPrimitive ? () => 0 : (k in o ? o[k] : (o[k] = stub())), construct: () => stub(), apply: () => stub()});
}
let zgrajenih = 0, unicenih = 0;
class Osnova {}
const ui = {applet: {Applet: Osnova, TextIconApplet: Osnova, IconApplet: Osnova, AllowedLayout: {}},
    popupMenu: {PopupBaseMenuItem: class { constructor() { zgrajenih++; } addActor() {} destroy() { unicenih++; } }, PopupSliderMenuItem: Osnova}};
const UP = {DeviceKind: {LINE_POWER: 1, BATTERY: 2, MOUSE: 5}, DeviceLevel: {NONE: 1}, DeviceState: {UNKNOWN: 0, FULLY_CHARGED: 4}, Device: {}};
const UPU = new Proxy({UPDeviceKind: UP.DeviceKind, UPDeviceLevel: UP.DeviceLevel, UPDeviceState: UP.DeviceState, reportsPreciseLevels: l => l === 1}, {get: (o, k) => o[k] || (() => '')});
const imports = {gi: new Proxy({UPowerGlib: UP}, {get: (o, k) => o[k] || stub()}), ui: new Proxy(ui, {get: (o, k) => o[k] || stub()}), misc: new Proxy({powerUtils: UPU}, {get: (o, k) => o[k] || stub()}),
    lang: {bind: (o, f) => f.bind(o)}, mainloop: stub(), gettext: stub()};
if (!String.prototype.format) String.prototype.format = function () { return this + [].join.call(arguments, '|'); };
const ctx = vm.createContext({imports, global: {logError() {}, settings: {get_strv: () => []}}, _: s => s, C_: (a, b) => b, ngettext: a => a, console});
vm.runInContext("String.prototype.format = function () { return this + [].join.call(arguments, '|'); };\n" + fs.readFileSync(process.argv[2], 'utf8') + '\n;this.A = CinnamonPowerApplet; this.D = BrightnessSlider;', ctx);

let naprave, primarna, napakaNaprav, cakajo;
const bat = (p) => ['/bat', 'v', 'm', 2, 'i', p, 4, 1, 0], mis = ['/mis', '', 'M', 5, 'i', 50, 2, 1, 0];
const zadnji = (a) => a[a.length - 1];                        // uradna koda ima pred povratnim klicem se Cancellable
const preklican = (a, x) => x[0] === a._cancellable && a._cancellable.c;
function nov() {
    const a = Object.create(ctx.A.prototype);
    cakajo = null; naprave = [bat(100)]; primarna = '/bat'; napakaNaprav = null; zgrajenih = unicenih = 0;
    const odgovor = (f) => cakajo ? cakajo.push(f) : f();
    Object.assign(a, {metadata: {uuid: 'u'}, settings: {finalize() {}}, _cancellable: {c: false, cancel() { this.c = true; }}, _deviceItems: [], _devices: [], aliases: [], menu: {addMenuItem() {}, destroy() {}}, _applet_tooltip: {destroy() {}}, labelinfo: 'nothing', showmulti: false, v_vrstici: null,
        set_applet_enabled() {}, set_applet_tooltip() {}, set_applet_label() {}, set_applet_icon_symbolic_name() {}, _getDeviceStatus: () => '',
        showDeviceInPanel(d) { this.v_vrstici = d[5]; }, _applet_icon: {}, brightness: {actor: {visible: false}}, keyboard: {actor: {visible: false}},
        _proxy: {Icon: 'i',
            GetPrimaryDeviceRemote(...x) { const p = primarna; odgovor(() => preklican(a, x) ? zadnji(x)(null, {matches: () => true}) : p ? zadnji(x)([[p, '', '', 2, 'i', 0, 4, 1, 0]], null) : zadnji(x)(null, {matches: () => false})); },
            GetDevicesRemote(...x) { const n = JSON.parse(JSON.stringify(naprave)), e = napakaNaprav; odgovor(() => preklican(a, x) ? zadnji(x)(null, {matches: () => true}) : zadnji(x)(e ? null : [n], e)); }}});
    // signal = kar je v tej kodi res priklopljeno na g-properties-changed
    a.signal = /g-properties-changed",\s*\(\) => this\._refreshDevices/.test(fs.readFileSync(process.argv[2], 'utf8')) ? () => a._refreshDevices() : () => a._devicesChanged();
    a._devicesChanged(); return a;
}
let napake = 0;
const preveri = (ime, p) => { console.log((p ? 'OK   ' : 'PADE ') + ime); if (!p) napake++; };
let a = nov(); for (let i = 0; i < 100; i++) a.signal();
preveri(`100 praznih signalov ne gradi menija (zgrajenih ${zgrajenih})`, zgrajenih === 1 && unicenih === 0);
naprave = [bat(57)]; a.signal(); preveri(`sprememba odstotka se pokaze (vrstica ${a.v_vrstici}, meni ${a._devices[0][5]})`, a.v_vrstici === 57 && a._devices[0][5] === 57);
naprave = [bat(57), mis]; a.signal(); preveri('nova naprava se pokaze', a._deviceItems.length === 2);
naprave = [bat(57)]; a.signal(); preveri('odklopljena naprava izgine', a._deviceItems.length === 1 && a._devices.length === 1);
let z = zgrajenih; a._devicesChanged(); preveri('izrecna zahteva vedno zgradi znova', zgrajenih === z + 1);
napakaNaprav = {matches: () => false}; a.signal(); preveri('napaka sprazni seznam', a._deviceItems.length === 0);
napakaNaprav = null; a.signal(); preveri('po napaki se seznam vrne', a._deviceItems.length === 1 && a.v_vrstici === 57);
a._proxy.Icon = 'j'; z = zgrajenih; a.signal(); preveri('sprememba ikone se pokaze', zgrajenih === z + 1);
a = nov(); cakajo = []; a.signal(); naprave = [bat(40)]; a.signal(); while (cakajo.length) cakajo.shift()();
preveri('prekrivajoca se odgovora: obvelja zadnji', a._devices[0][5] === 40 && a.v_vrstici === 40 && a._deviceItems.length === 1);
a = nov(); cakajo = []; a.signal(); const f0 = cakajo.shift(); f0(); a.signal(); z = zgrajenih; while (cakajo.length) cakajo.shift()();
preveri('prekrivanje brez sprememb ne gradi menija', zgrajenih === z);
a = nov(); primarna = null; naprave = []; let vidno = null; a.set_applet_enabled = (v) => { vidno = v; }; a.signal(); const prej = vidno;
a.brightness.actor.visible = true; a.signal(); preveri('drsnik svetlosti se pokaze pozneje: dodatek ni vec skrit', prej === false && vidno === true);
a = nov(); naprave = [bat(30)]; const pravi = a.showDeviceInPanel; a.showDeviceInPanel = () => { throw new Error('x'); }; try { a.signal(); } catch (e) {}
a.showDeviceInPanel = pravi; a.signal(); preveri('po izjemi sredi gradnje naslednji signal popravi prikaz', a.v_vrstici === 30);
a = nov(); cakajo = []; naprave = [bat(20)]; a.signal(); a.on_applet_removed_from_panel(); z = zgrajenih; while (cakajo.length) cakajo.shift()();
preveri('odgovor po odstranitvi iz vrstice ne gradi vec menija', zgrajenih === z);
a = nov(); cakajo = []; naprave = [bat(20)]; a.signal(); cakajo.shift()(); a.on_applet_removed_from_panel(); z = zgrajenih; while (cakajo.length) cakajo.shift()();
preveri('drugi odgovor po odstranitvi iz vrstice ne gradi vec menija', zgrajenih === z);
a = nov(); const odklop = []; a._proxyPropsId = 7; a._deviceAliasesId = 8; a._proxy.disconnect = i => odklop.push(i); ctx.global.settings.disconnect = i => odklop.push(i); a.on_applet_removed_from_panel();
preveri('odstranitev odklopi signal csd-power in vzdevke', odklop.includes(7) && odklop.includes(8));
for (const [ime, i, v] of [['cas do praznjenja', 7, 600], ['stanje polnjenja', 6, 2]]) {
    a = nov(); z = zgrajenih; const b = bat(100); b[i] = v; naprave = [b]; a.signal(); preveri(`sprememba se pokaze: ${ime}`, zgrajenih === z + 1);
}
a = nov(); const konec = []; a._editModeId = 9; ctx.global.settings.disconnect = i => konec.push(i); a.settings.finalize = () => konec.push('nastavitve');
a.brightness._changedId = 10; a.brightness._proxy = {disconnectSignal: i => konec.push(i)}; a.keyboard._changedId = 11; a.keyboard._proxy = {disconnectSignal: i => konec.push(i)};
a.on_applet_removed_from_panel();
preveri('odstranitev odklopi nacin urejanja, drsnika in nastavitve', [9, 10, 11, 'nastavitve'].every(x => konec.includes(x)));
const d = Object.create(ctx.D.prototype); let priklopov = 0;
Object.assign(d, {_applet: {_removed: true, menu: {connect() { priklopov++; }}}, actor: {show() {}, hide() {}}, _updateBrightnessLabel() {}, setValue() {}, connect() {},
    _proxy: {connectSignal() { priklopov++; return 1; }, GetStepRemote() {}}});
d._dbusAcquired([50], null); preveri('drsnik po odstranitvi appleta ne priklopi signalov', priklopov === 0);
a = nov(); cakajo = []; naprave = [bat(70)]; a.signal(); cakajo.shift()(); naprave = [bat(60)]; a.signal(); cakajo.pop()();
while (cakajo.length) cakajo.pop()();     // novejsi odgovor pride prvi
preveri(`starejsi odgovor ne prepise novejsega (vrstica ${a.v_vrstici})`, a.v_vrstici === 60 && a._devices[0][5] === 60);
a = nov(); cakajo = []; const odgovori = []; for (let i = 0; i < 5; i++) { naprave = [bat(50 - i)]; a.signal(); cakajo.pop()(); }
while (cakajo.length) { cakajo.shift()(); odgovori.push(a.v_vrstici); }
preveri('neprekinjeni signali prikaza ne ustavijo', a.v_vrstici === 46 && odgovori.includes(50));
a = nov(); const pospravljeno = []; a.menu.destroy = () => pospravljeno.push('meni'); a._applet_tooltip = {destroy() { pospravljeno.push('namig'); }};
a.on_applet_removed_from_panel(); preveri('odstranitev pospravi meni in namig', pospravljeno.join() === 'meni,namig');
process.exit(napake ? 1 : 0);
