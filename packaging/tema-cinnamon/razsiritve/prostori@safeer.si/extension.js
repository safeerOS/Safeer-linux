// Safeer Prostori (Mission Control / Spaces) - Cinnamon/Muffin razsiritev (GJS).
// Zivi 60 fps kloni oken (Clutter.Clone nad Meta.WindowActor), zgornji trak prostorov (+ / x / povleci-in-spusti)
// in varen zgornji rob z zascito kotov in zadrzkom po vzoru Deskflow (brez nakljucnih sprozitev na gumbu za zaprtje).
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Meta = imports.gi.Meta;
const St = imports.gi.St;
const Main = imports.ui.main;
const DND = imports.ui.dnd;

const UUID = "prostori@safeer.si";
// Deskflow vzorec za rob zaslona: 96 px mrtva cona v kotih (gumb Zapri / meni) + 140 ms zadrzek na zgornjem robu.
const ROBNI_ODMIK_PX = 96;
const ZADRZEK_ROBA_MS = 140;
const CAS_ANIMACIJE_MS = 180;
const NAJVEC_PROSTOROV = 12;

let _razsiritev = null;

function _zmanjsanoGibanje() {
    try {
        let s = new Gio.Settings({ schema_id: "org.cinnamon.desktop.interface" });
        return !s.get_boolean("enable-animations");
    } catch (e) {
        return false;
    }
}

function _normalnaOkna(prostor) {
    return prostor.list_windows().filter(function (w) {
        if (!w || w.is_skip_taskbar() || w.is_on_all_workspaces()) return false;
        let t = w.get_window_type();
        return t === Meta.WindowType.NORMAL || t === Meta.WindowType.DIALOG;
    });
}

function ProstoriRazsiritev() {
    this._init();
}

ProstoriRazsiritev.prototype = {
    _init: function () {
        this._odprto = false;
        this._sloj = null;
        this._gumbPult = null;
        this._gumbNapis = null;
        this._wsSignali = [];
        this._robCasovnik = 0;
        this._robOd = 0;
        this._robSprozen = false;
        this._robZadnjiPregled = 0;
        this._robVklopljen = false;
        this._vleceOkno = null;
        this._izbranProstor = 0;
    },

    _preberiRobNastavitev: function () {
        let zdaj = GLib.get_monotonic_time() / 1000;
        if (zdaj - this._robZadnjiPregled < 2000) return this._robVklopljen;
        this._robZadnjiPregled = zdaj;
        try {
            let pot = GLib.build_filenamev([GLib.get_user_config_dir(), "safeer-os", "os.json"]);
            let [ok, vsebina] = GLib.file_get_contents(pot);
            if (ok && vsebina) {
                let d = JSON.parse(imports.byteArray.toString(vsebina));
                this._robVklopljen = !!(d && d.prostori_rob === true);
                return this._robVklopljen;
            }
        } catch (e) {}
        this._robVklopljen = false;
        return false;
    },

    enable: function () {
        this._povezave = [];
        try {
            Main.keybindingManager.addHotKey(
                "safeer-prostori-mission-control",
                "<Super>Up",
                this.preklopi.bind(this)
            );
        } catch (e) {
            global.logWarning(UUID + ": bliznjica ni dodana: " + e);
        }
        this._dodajGumbVPult();
        // Deskflow-slog zgornjega roba (z mrtvo cono v kotih in zadrzkom): preveri polozaj kazalca vsakih 60 ms.
        this._robCasovnik = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 60, this._preveriRob.bind(this));
    },

    disable: function () {
        this.zapri();
        this._odstraniGumbIzPulta();
        if (this._robCasovnik) {
            GLib.source_remove(this._robCasovnik);
            this._robCasovnik = 0;
        }
        try {
            Main.keybindingManager.removeHotKey("safeer-prostori-mission-control");
        } catch (e) {}
        this._povezave = [];
    },

    _posodobiGumbPulta: function () {
        if (!this._gumbNapis) return;
        try {
            let wm = global.workspace_manager;
            let idx = wm.get_active_workspace_index() + 1;
            let skupaj = wm.n_workspaces;
            this._gumbNapis.text = "⊞ " + idx + "/" + skupaj;
        } catch (e) {}
    },

    _najdiPult: function () {
        if (Main.panelManager) {
            let mon = Main.layoutManager ? Main.layoutManager.primaryIndex : 0;
            let pulti = Main.panelManager.getPanelsInMonitor ? Main.panelManager.getPanelsInMonitor(mon) : null;
            if (pulti && pulti.length) return pulti[0];
            if (Main.panelManager.panels) {
                for (let i = 0; i < Main.panelManager.panels.length; i++) {
                    if (Main.panelManager.panels[i]) return Main.panelManager.panels[i];
                }
            }
        }
        return Main.panel || null;
    },

    _dodajGumbVPult: function () {
        this._odstraniGumbIzPulta();
        try {
            let plosca = this._najdiPult();
            let pult = plosca && (plosca._leftBox || plosca._rightBox || plosca._centerBox);
            if (!pult) {
                global.logWarning(UUID + ": pulta ni bilo mogoce najti");
                return;
            }
            this._gumbNapis = new St.Label({
                text: "⊞ 1",
                y_align: Clutter.ActorAlign.CENTER,
                style: "color: #ffffff; font-weight: bold; font-size: 13px; padding: 0 4px;"
            });
            this._gumbPult = new St.Button({
                child: this._gumbNapis,
                reactive: true,
                can_focus: true,
                track_hover: true,
                style_class: "panel-button",
                style: "padding: 2px 10px; margin: 2px 4px; border-radius: 6px; background-color: rgba(255,255,255,0.12);"
            });
            // Levi klik: odpre/zapre Mission Control; desni klik: doda nov prostor; kolesce: preklopi sosednji prostor.
            this._gumbPult.connect("button-press-event", (function (_a, ev) {
                let gumb = ev.get_button();
                if (gumb === 1) {
                    this.preklopi();
                    return Clutter.EVENT_STOP;
                }
                if (gumb === 3) {
                    this._dodajProstor(null);
                    this._preklopiProstor(global.workspace_manager.n_workspaces - 1);
                    return Clutter.EVENT_STOP;
                }
                return Clutter.EVENT_PROPAGATE;
            }).bind(this));
            this._gumbPult.connect("scroll-event", (function (_a, ev) {
                let smer = ev.get_scroll_direction();
                let wm = global.workspace_manager;
                let idx = wm.get_active_workspace_index();
                if (smer === Clutter.ScrollDirection.UP || smer === Clutter.ScrollDirection.LEFT) {
                    if (idx > 0) wm.get_workspace_by_index(idx - 1).activate(global.get_current_time());
                    return Clutter.EVENT_STOP;
                }
                if (smer === Clutter.ScrollDirection.DOWN || smer === Clutter.ScrollDirection.RIGHT) {
                    if (idx + 1 < wm.n_workspaces) wm.get_workspace_by_index(idx + 1).activate(global.get_current_time());
                    return Clutter.EVENT_STOP;
                }
                return Clutter.EVENT_PROPAGATE;
            }).bind(this));
            pult.add_child(this._gumbPult);
            let wm = global.workspace_manager;
            this._wsSignali = [
                wm.connect("active-workspace-changed", this._posodobiGumbPulta.bind(this)),
                wm.connect("workspace-added", this._posodobiGumbPulta.bind(this)),
                wm.connect("workspace-removed", this._posodobiGumbPulta.bind(this))
            ];
            this._posodobiGumbPulta();
        } catch (e) {
            global.logWarning(UUID + ": gumba v pultu ni bilo mogoce dodati: " + e);
        }
    },

    _odstraniGumbIzPulta: function () {
        if (this._wsSignali && this._wsSignali.length) {
            let wm = global.workspace_manager;
            this._wsSignali.forEach(function (id) {
                try { wm.disconnect(id); } catch (e) {}
            });
            this._wsSignali = [];
        }
        if (this._gumbPult) {
            try {
                let stars = this._gumbPult.get_parent();
                if (stars) stars.remove_child(this._gumbPult);
                this._gumbPult.destroy();
            } catch (e) {}
            this._gumbPult = null;
            this._gumbNapis = null;
        }
    },

    _preveriRob: function () {
        if (!this._preberiRobNastavitev()) {
            this._robOd = 0;
            this._robSprozen = false;
            return GLib.SOURCE_CONTINUE;
        }
        try {
            let [x, y, mods] = global.get_pointer();
            let mon = Main.layoutManager.primaryMonitor;
            if (!mon) return GLib.SOURCE_CONTINUE;
            // Med vlecenjem (pritisnjen gumb miske) ali v kotni mrtvi coni (Deskflow cornerSize) se ne sprozi.
            let gumbDol = (mods & Clutter.ModifierType.BUTTON1_MASK) !== 0;
            let vVarneRobu = !gumbDol && y <= mon.y + 1 &&
                x >= mon.x + ROBNI_ODMIK_PX && x <= mon.x + mon.width - ROBNI_ODMIK_PX;
            if (!vVarneRobu) {
                this._robOd = 0;
                this._robSprozen = false;
                return GLib.SOURCE_CONTINUE;
            }
            if (this._odprto || this._robSprozen) {
                this._robOd = 0;
                return GLib.SOURCE_CONTINUE;
            }
            let zdaj = GLib.get_monotonic_time() / 1000;
            if (!this._robOd) {
                this._robOd = zdaj;
            } else if (zdaj - this._robOd >= ZADRZEK_ROBA_MS) {
                this._robOd = 0;
                this._robSprozen = true;
                this.odpri();
            }
        } catch (e) {}
        return GLib.SOURCE_CONTINUE;
    },

    preklopi: function () {
        if (this._odprto) this.zapri();
        else this.odpri();
    },

    odpri: function () {
        if (this._odprto) return;
        this._odprto = true;
        this._izbranProstor = global.workspace_manager.get_active_workspace_index();
        let mon = Main.layoutManager.primaryMonitor;
        if (!mon) {
            this._odprto = false;
            return;
        }

        this._sloj = new St.BoxLayout({
            vertical: true,
            reactive: true,
            x: mon.x,
            y: mon.y,
            width: mon.width,
            height: mon.height,
            style: "background-color: rgba(12, 16, 22, 0.86); padding: 24px 32px; spacing: 20px;"
        });

        this._sloj.connect("button-press-event", (function (_a, ev) {
            if (ev.get_source() === this._sloj) this.zapri();
            return Clutter.EVENT_STOP;
        }).bind(this));

        this._sloj.connect("key-press-event", (function (_a, ev) {
            let sym = ev.get_key_symbol();
            if (sym === Clutter.KEY_Escape) {
                this.zapri();
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Left || sym === Clutter.KEY_Right) {
                let n = global.workspace_manager.n_workspaces;
                let smer = sym === Clutter.KEY_Right ? 1 : -1;
                this._izbranProstor = (this._izbranProstor + smer + n) % n;
                this._osveziVsebino();
                return Clutter.EVENT_STOP;
            }
            if (sym === Clutter.KEY_Return || sym === Clutter.KEY_KP_Enter) {
                this._preklopiProstor(this._izbranProstor);
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        }).bind(this));

        this._trak = new St.BoxLayout({
            vertical: false,
            x_align: Clutter.ActorAlign.CENTER,
            style: "spacing: 14px; padding: 8px 0;"
        });
        this._mreza = new St.Widget({
            layout_manager: new Clutter.GridLayout({ row_spacing: 18, column_spacing: 18 }),
            x_expand: true,
            y_expand: true
        });
        this._sloj.add_child(this._trak);
        this._sloj.add_child(this._mreza);

        Main.uiGroup.add_child(this._sloj);
        Main.pushModal(this._sloj);
        this._osveziVsebino();

        if (!_zmanjsanoGibanje()) {
            this._sloj.opacity = 0;
            this._sloj.ease({
                opacity: 255,
                duration: CAS_ANIMACIJE_MS,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD
            });
        }
    },

    zapri: function () {
        if (!this._odprto) return;
        this._odprto = false;
        this._vleceOkno = null;
        if (this._sloj) {
            try { Main.popModal(this._sloj); } catch (e) {}
            try { Main.uiGroup.remove_child(this._sloj); } catch (e) {}
            try { this._sloj.destroy(); } catch (e) {}
            this._sloj = null;
            this._trak = null;
            this._mreza = null;
        }
    },

    _preklopiProstor: function (idx) {
        let ws = global.workspace_manager.get_workspace_by_index(idx);
        this.zapri();
        if (ws) ws.activate(global.get_current_time());
    },

    _dodajProstor: function (oknoZaPremik) {
        let wm = global.workspace_manager;
        if (wm.n_workspaces >= NAJVEC_PROSTOROV) return;
        Main._addWorkspace();
        let nov = wm.n_workspaces - 1;
        if (oknoZaPremik) {
            oknoZaPremik.change_workspace_by_index(nov, false);
        }
        this._izbranProstor = nov;
        this._osveziVsebino();
    },

    _odstraniProstor: function (idx) {
        let wm = global.workspace_manager;
        if (wm.n_workspaces <= 1) return;
        let ws = wm.get_workspace_by_index(idx);
        if (!ws) return;
        let cilj = idx > 0 ? idx - 1 : 0;
        _normalnaOkna(ws).forEach(function (w) { w.change_workspace_by_index(cilj, false); });
        Main._removeWorkspace(ws);
        this._izbranProstor = Math.min(this._izbranProstor, wm.n_workspaces - 1);
        this._osveziVsebino();
    },

    _osveziVsebino: function () {
        if (!this._trak || !this._mreza) return;
        this._trak.destroy_all_children();
        this._mreza.destroy_all_children();

        let wm = global.workspace_manager;
        let n = wm.n_workspaces;
        for (let i = 0; i < n; i++) {
            this._dodajPloscicoProstora(i, n);
        }
        if (n < NAJVEC_PROSTOROV) {
            let plus = new St.Button({
                label: "+",
                style: "width: 64px; height: 92px; border-radius: 12px; font-size: 26px; " +
                    "border: 2px dashed rgba(255,255,255,0.35); color: #ffffff;"
            });
            plus.connect("clicked", (function () { this._dodajProstor(null); }).bind(this));
            plus._delegate = {
                acceptDrop: (function (source) {
                    if (source && source._safeerOkno) {
                        this._dodajProstor(source._safeerOkno);
                        return true;
                    }
                    return false;
                }).bind(this)
            };
            this._trak.add_child(plus);
        }

        this._narisiZiveKlone(this._izbranProstor);
    },

    _dodajPloscicoProstora: function (idx, skupaj) {
        let ws = global.workspace_manager.get_workspace_by_index(idx);
        let aktiven = idx === this._izbranProstor;
        let okna = ws ? _normalnaOkna(ws) : [];
        let ime = Main.getWorkspaceName(idx) || ("Namizje " + (idx + 1));

        let kartica = new St.BoxLayout({
            vertical: true,
            reactive: true,
            style: "width: 176px; padding: 8px; border-radius: 12px; spacing: 6px; " +
                "background-color: rgba(255,255,255," + (aktiven ? "0.16" : "0.07") + "); " +
                "border: 2px solid " + (aktiven ? "#4ade80" : "rgba(255,255,255,0.16)") + ";"
        });

        let glava = new St.BoxLayout({ vertical: false });
        let napis = new St.Label({
            text: ime + " (" + okna.length + ")",
            x_expand: true,
            style: "color: #ffffff; font-size: 12px; font-weight: bold;"
        });
        glava.add_child(napis);
        if (skupaj > 1) {
            let xGumb = new St.Button({
                label: "×",
                style: "width: 20px; height: 20px; border-radius: 10px; color: #ffffff; background-color: rgba(0,0,0,0.4);"
            });
            xGumb.connect("clicked", (function () { this._odstraniProstor(idx); }).bind(this));
            glava.add_child(xGumb);
        }
        kartica.add_child(glava);

        kartica.connect("button-press-event", (function (_a, ev) {
            if (ev.get_click_count() >= 2 || idx === this._izbranProstor) {
                this._preklopiProstor(idx);
            } else {
                this._izbranProstor = idx;
                this._osveziVsebino();
            }
            return Clutter.EVENT_STOP;
        }).bind(this));

        kartica._delegate = {
            acceptDrop: (function (source) {
                if (source && source._safeerOkno) {
                    source._safeerOkno.change_workspace_by_index(idx, false);
                    this._osveziVsebino();
                    return true;
                }
                return false;
            }).bind(this)
        };
        this._trak.add_child(kartica);
    },

    _narisiZiveKlone: function (idx) {
        let ws = global.workspace_manager.get_workspace_by_index(idx);
        if (!ws) return;
        let okna = _normalnaOkna(ws);
        let mon = Main.layoutManager.primaryMonitor;
        if (!mon || !okna.length) return;

        let stolpcev = Math.max(1, Math.ceil(Math.sqrt(okna.length)));
        let vrstic = Math.max(1, Math.ceil(okna.length / stolpcev));
        let maxW = Math.floor((mon.width - 120 - (stolpcev - 1) * 18) / stolpcev);
        let maxH = Math.floor((mon.height - 230 - (vrstic - 1) * 18) / vrstic);
        let layout = this._mreza.layout_manager;

        okna.forEach((function (win, i) {
            let actor = win.get_compositor_private();
            let ovoj = new St.BoxLayout({
                vertical: true,
                reactive: true,
                style: "padding: 8px; border-radius: 12px; spacing: 6px; " +
                    "background-color: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.18);"
            });
            ovoj._delegate = { _safeerOkno: win };
            if (actor) {
                let [aw, ah] = actor.get_size();
                let merilo = Math.min(1, maxW / Math.max(1, aw), (maxH - 28) / Math.max(1, ah));
                let klon = new Clutter.Clone({
                    source: actor,
                    width: Math.max(80, Math.floor(aw * merilo)),
                    height: Math.max(50, Math.floor(ah * merilo))
                });
                ovoj.add_child(klon);
            }
            ovoj.add_child(new St.Label({
                text: win.get_title() || "",
                style: "color: #ffffff; font-size: 12px; max-width: " + maxW + "px;"
            }));
            ovoj.connect("button-release-event", (function () {
                this.zapri();
                ws.activate(global.get_current_time());
                win.activate(global.get_current_time());
                return Clutter.EVENT_STOP;
            }).bind(this));
            try { DND.makeDraggable(ovoj, { restoreOnSuccess: false }); } catch (e) {}
            layout.attach(ovoj, i % stolpcev, Math.floor(i / stolpcev), 1, 1);
        }).bind(this));
    }
};

function init() {
    _razsiritev = new ProstoriRazsiritev();
}

function enable() {
    if (_razsiritev) _razsiritev.enable();
}

function disable() {
    if (_razsiritev) _razsiritev.disable();
}
