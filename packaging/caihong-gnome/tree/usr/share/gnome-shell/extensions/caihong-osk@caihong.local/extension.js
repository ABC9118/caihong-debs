// caihong-osk —— 顶栏屏幕键盘按钮
//
// 背景：把 org.gnome.desktop.a11y.applications screen-keyboard-enabled 关掉之后，
// 触摸输入框不会再自己蹦出键盘，但也就没有入口能主动叫出它。
// 这个扩展在顶栏放一个键盘图标，点一下调 Main.keyboard.open()——
// 这是 Shell 内部接口，强制打开虚拟键盘，不受 screen-keyboard-enabled 限制，
// 所以可以和“蓝牙键盘连上就自动禁自动弹”共存。

import GObject from 'gi://GObject';
import Clutter from 'gi://Clutter';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

const OskButton = GObject.registerClass(
class OskButton extends PanelMenu.Button {
    _init() {
        super._init(0.0, '屏幕键盘', true);

        this.add_child(new St.Icon({
            icon_name: 'input-keyboard-symbolic',
            style_class: 'system-status-icon',
        }));

        this.connect('button-press-event', () => {
            try {
                Main.keyboard.open(Main.layoutManager.primaryIndex);
            } catch (e) {
                // 兼容旧版 Shell：退到旧签名
                try {
                    Main.keyboard.open();
                } catch (e2) {
                    logError(e2, 'caihong-osk: 打开虚拟键盘失败');
                }
            }
            return Clutter.EVENT_STOP;
        });
    }
});

export default class CaihongOskExtension extends Extension {
    enable() {
        this._button = new OskButton();
        Main.panel.addToStatusArea('caihong-osk', this._button);
    }

    disable() {
        if (this._button) {
            this._button.destroy();
            this._button = null;
        }
    }
}
