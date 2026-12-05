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

为什么不能直接以 root 调 gdbus（v0.2 踩过的坑）：
本服务以 root 跑，直接 gdbus call --session 连 /run/user/1000/bus 时，
GNOME Shell 会按调用者的 session 做权限校验，root 不属于该会话，
调用被拒，而输出被 DEVNULL 吞掉，所以日志里干干净净、按键却毫无反应。
现在统一用 runuser -u ubuntu 降权到会话主，再注入 XDG_RUNTIME_DIR 和
DBUS_SESSION_BUS_ADDRESS，并把返回码和输出写进 journal。

设计取舍：
- 不 grab（EVIOCGRAB）：只读不独占。万一本进程挂了，电源键不会被永久抱死。
- 短按 <800ms -> org.gnome.ScreenSaver.SetActive(true)，即锁屏息屏
  （GNOME 没有单独“只关屏不锁屏”的 D-Bus 接口，SetActive 是唯一稳定入口）
- 长按 >=800ms -> org.gnome.SessionManager.RequestShutdown，即 GNOME 关机确认框

恢复方法：
  systemctl stop caihong-pwrkey-gnome
  gsettings set org.gnome.settings-daemon.plugins.power power-button-action 'interactive'
"""

import glob
import os
import pwd
import select
import struct
import subprocess
import sys
import time

KEY_POWER = 116
EV_KEY = 1
EVENT_SIZE = 24              # 64 位 struct input_event
LONG_PRESS_MS = 800.0
SESSION_UID = int(os.environ.get('CAIHONG_SESSION_UID', '1000'))

try:
    SESSION_USER = pwd.getpwuid(SESSION_UID).pw_name
except KeyError:  # noqa: PERF203
    SESSION_USER = 'ubuntu'


def log(msg):
    sys.stderr.write(msg + '\n')
    sys.stderr.flush()


def call(*argv, tag=''):
    """以会话用户身份调 session bus 上的方法，返回是否成功。"""
    cmd = [
        'runuser', '-u', SESSION_USER, '--',
        'env',
        f'XDG_RUNTIME_DIR=/run/user/{SESSION_UID}',
        f'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{SESSION_UID}/bus',
    ] + list(argv)
    try:
        p = subprocess.run(cmd, timeout=8, check=False,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception as exc:  # noqa: BLE001
        log(f'{tag}: 执行失败 {type(exc).__name__}: {exc}')
        return False
    out = (p.stdout or b'').decode('utf-8', 'replace').strip().replace('\n', ' ')
    if p.returncode != 0:
        log(f'{tag}: 失败 rc={p.returncode} {out[:240]}')
        return False
    log(f'{tag}: ok {out[:160]}')
    return True


def screen_off():
    return call('gdbus', 'call', '--session',
                '--dest', 'org.gnome.ScreenSaver',
                '--object-path', '/org/gnome/ScreenSaver',
                '--method', 'org.gnome.ScreenSaver.SetActive', 'true',
                tag='short/screen-off')


def power_menu():
    return call('gdbus', 'call', '--session',
                '--dest', 'org.gnome.SessionManager',
                '--object-path', '/org/gnome/SessionManager',
                '--method', 'org.gnome.SessionManager.RequestShutdown',
                tag='long/power-menu')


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
            log(f'key release held={held:.0f}ms')
            if held >= LONG_PRESS_MS:
                power_menu()
            else:
                screen_off()


def main():
    log(f'caihong-pwrkey-gnome 启动，会话用户 {SESSION_USER} (uid {SESSION_UID})')
    bus = f'/run/user/{SESSION_UID}/bus'
    if not os.path.exists(bus):
        log(f'警告: {bus} 不存在，桌面会话可能还没起来')
    while True:
        path, name = find_device()
        if not path:
            time.sleep(3)
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            log(f'打开 {path} 失败: {exc}')
            time.sleep(3)
            continue
        log(f'监听 {path} ({name})')
        state = {'pressed': None, 'long_fired': False}
        try:
            while True:
                ready, _, _ = select.select([fd], [], [], 0.2)
                if ready:
                    pump(fd, state)
                elif state['pressed'] and not state['long_fired']:
                    if (time.time() - state['pressed']) * 1000.0 >= LONG_PRESS_MS:
                        log('key held past threshold')
                        power_menu()
                        state['long_fired'] = True
        except OSError as exc:
            log(f'读事件出错: {exc}')
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(2)


if __name__ == '__main__':
    main()
