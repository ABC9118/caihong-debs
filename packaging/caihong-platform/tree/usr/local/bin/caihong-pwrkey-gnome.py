#!/usr/bin/env python3
"""caihong-pwrkey-gnome —— 短按电源键息屏，长按弹 GNOME 关机确认。

为什么需要它：
GNOME 的 power-button-action 只能选 nothing/suspend/hibernate/
interactive/logout/shutdown/restart，没有一个值叫“仅关屏”。
所以需要：
  GNOME 侧  power-button-action='nothing'
  logind 侧 HandlePowerKey=ignore
  gschema 侧（caihong-gnome 的 override 提供）
由本进程做唯一处理者。

设计取舍：
- 不 grab（EVIOCGRAB）：只读不独占。万一本进程挂了，电源键不会被永久抱死，
  systemd Restart=always 再拉起来即可。
- 以 root 运行（读 /dev/input/event* 需要权限），调 gdbus 时注入
  uid 1000 的会话 bus（pkexec/system service 拿不到 DBUS_SESSION_BUS_ADDRESS）。
- 短按 <800ms -> org.gnome.ScreenSaver.SetActive(true)，即锁屏息屏
- 长按 >=800ms -> org.gnome.SessionManager.RequestShutdown，即 GNOME 关机确认框

恢复方法（如果本服务挂了想找回原行为）：
  systemctl stop caihong-pwrkey-gnome
  gsettings set org.gnome.settings-daemon.plugins.power power-button-action 'interactive'
"""

import glob
import os
import select
import struct
import subprocess
import sys
import time

KEY_POWER = 116
EV_KEY = 1
EVENT_SIZE = 24              # 64 位 struct input_event
LONG_PRESS_MS = 800.0
SESSION_UID = os.environ.get('CAIHONG_SESSION_UID', '1000')


def session_env():
    env = dict(os.environ)
    bus = f'/run/user/{SESSION_UID}/bus'
    if os.path.exists(bus):
        env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=' + bus
        env['XDG_RUNTIME_DIR'] = f'/run/user/{SESSION_UID}'
    return env


def call(*argv):
    try:
        subprocess.run(argv, env=session_env(), timeout=6, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f'call failed ({argv[0]}): {exc}\n')


def screen_off():
    call('gdbus', 'call', '--session',
         '--dest', 'org.gnome.ScreenSaver',
         '--object-path', '/org/gnome/ScreenSaver',
         '--method', 'org.gnome.ScreenSaver.SetActive', 'true')


def power_menu():
    call('gdbus', 'call', '--session',
         '--dest', 'org.gnome.SessionManager',
         '--object-path', '/org/gnome/SessionManager',
         '--method', 'org.gnome.SessionManager.RequestShutdown')


def find_device():
    for path in sorted(glob.glob('/dev/input/event*')):
        name_file = os.path.join('/sys/class/input',
                                 os.path.basename(path), 'device', 'name')
        try:
            with open(name_file) as fh:
                name = fh.read().strip()
        except OSError:
            continue
        low = name.lower()
        if 'pwrkey' in low or 'power' in low:
            return path, name
    return None, None


def pump(fd, state):
    data = os.read(fd, EVENT_SIZE * 64)
    for off in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
        _s, _u, etype, code, value = struct.unpack(
            'llHHi', data[off:off + EVENT_SIZE])
        if etype != EV_KEY or code != KEY_POWER:
            continue
        if value == 1:
            state['pressed'] = time.time()
            state['long_fired'] = False
        elif value == 0:
            start = state.get('pressed')
            state['pressed'] = None
            if start is None:
                continue
            if state.get('long_fired'):
                state['long_fired'] = False
                continue
            held = (time.time() - start) * 1000.0
            if held >= LONG_PRESS_MS:
                power_menu()
            else:
                screen_off()


def main():
    while True:
        path, name = find_device()
        if not path:
            time.sleep(3)
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            sys.stderr.write(f'open {path}: {exc}\n')
            time.sleep(3)
            continue
        sys.stderr.write(f'watching {path} ({name})\n')
        state = {'pressed': None, 'long_fired': False}
        try:
            while True:
                ready, _, _ = select.select([fd], [], [], 0.2)
                if ready:
                    pump(fd, state)
                elif state['pressed'] and not state['long_fired']:
                    if (time.time() - state['pressed']) * 1000.0 >= LONG_PRESS_MS:
                        power_menu()
                        state['long_fired'] = True
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(2)


if __name__ == '__main__':
    main()
