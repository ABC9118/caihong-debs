// caihong-osk —— 顶栏屏幕键盘按钮 + 关掉「触摸自动弹出」
//
// 为什么需要这个扩展：GNOME 50 的 KeyboardManager._syncEnabled() 是
//     enabled = a11y开关 || (seat.touch_mode && 上次输入是触摸屏)
// 平板永远处于 touch_mode，所以后半段恒真 —— 把
// org.gnome.desktop.a11y.applications screen-keyboard-enabled 设成 false
// 也挡不住触摸输入框自动弹键盘（这就是「开关没效果」的真正原因）。
// 这里把 seat 的 touch_mode 在 JS 层屏蔽掉，让那个 OR 的后半段恒假，
// 于是 a11y 开关重新变成真正的开关。
//
// 键盘被销毁之后 Main.keyboard.open() 也没有对象可开，所以按钮点击时：
//   1) 临时把 a11y 开关置 true（Shell 会新建 Keyboard）
//   2) 调 open() 显示
//   3) 键盘收起来后把开关改回 false，下次触摸仍然不会自动弹

import GObject from 'gi://GObject';
import Clutter from 'gi://Clutter';
import St from 'gi://St';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

const A11Y_SCHEMA = 'org.gnome.desktop.a11y.applications';
const SHOW_KEYBOARD = 'screen-keyboard-enabled';

const OskButton = GObject.registerClass(
class OskButton extends PanelMenu.Button {
    _init(settings) {
        super._init(0.0, '屏幕键盘', true);
        this._settings = settings;
        this._pendingHide = false;
        this._retries = 0;

        this.add_child(new St.Icon({
            icon_name: 'input-keyboard-symbolic',
            style_class: 'system-status-icon',
        }));

        this.connect('button-press-event', () => this._toggle());
        Main.keyboard.connect('visibility-changed', () => this._onVisibility());
    }

    _toggle() {
        const kb = Main.keyboard;
        if (kb.visible) {
            kb.close();
            return Clutter.EVENT_STOP;
        }
        if (kb.keyboardActor) {
            kb.open(Main.layoutManager.primaryIndex);
            return Clutter.EVENT_STOP;
        }
        // 没有 Keyboard 对象时 open() 是空操作（KeyboardManager.open 里
        // if (this._keyboard) this._keyboard.open()）。set_boolean 走 dconf，
        // 'changed' 要等下一轮主循环才到 _syncEnabled，所以必须轮询等 actor 建好，
        // 不能设完立刻 open —— 那就是「按钮点了没反应」。
        this._pendingHide = true;
        this._settings.set_boolean(SHOW_KEYBOARD, true);
        this._retries = 12;
        this._pollOpen();
        return Clutter.EVENT_STOP;
    }

    _pollOpen() {
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 80, () => {
            const kb = Main.keyboard;
            if (!kb)
                return GLib.SOURCE_REMOVE;
            if (kb.keyboardActor) {
                kb.open(Main.layoutManager.primaryIndex);
                return GLib.SOURCE_REMOVE;
            }
            if (--this._retries <= 0) {
                this._pendingHide = false;
                this._settings.set_boolean(SHOW_KEYBOARD, false);
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _onVisibility() {
        if (!this._pendingHide || Main.keyboard.visible)
            return;
        this._pendingHide = false;
        this._settings.set_boolean(SHOW_KEYBOARD, false);
    }
});

export default class CaihongOskExtension extends Extension {
    enable() {
        this._settings = new Gio.Settings({ schema_id: A11Y_SCHEMA });
        this._button = new OskButton(this._settings);
        Main.panel.addToStatusArea('caihong-osk', this._button);
        this._guardTouchMode();
    }

    disable() {
        this._restoreTouchMode();
        if (this._button) {
            this._button.destroy();
            this._button = null;
        }
        this._settings = null;
    }

    _guardTouchMode() {
        const kb = Main.keyboard;
        if (!kb || !kb._seat || typeof kb._syncEnabled !== 'function') {
            log('caihong-osk: 拿不到 KeyboardManager，跳过 touch_mode 屏蔽');
            return;
        }
        this._seat = kb._seat;
        this._origTouchMode = this._seat.get_touch_mode;
        // 实例上覆盖原型方法：touch_mode 恒 false，OR 的后半段永远不成立
        this._seat.get_touch_mode = () => false;
        this._syncEnabled = kb._syncEnabled.bind(kb);
        this._syncEnabled();
    }

    _restoreTouchMode() {
        if (this._seat && this._origTouchMode) {
            this._seat.get_touch_mode = this._origTouchMode;
            this._seat = null;
            this._origTouchMode = null;
        }
        if (this._syncEnabled) {
            this._syncEnabled();
            this._syncEnabled = null;
        }
    }
}
