#!/usr/bin/env python3
"""caihong kShimC 状态写入器（Linux 侧）。

切换系统 = 改 ARMADA_BOOT 分区里 kshim/state.env 的 default_target，
再由开机菜单接管。boot_a / dtbo_a 一个字节都不动。

state.env 格式来自 kShimC `boot/vendor/kshim/src/core/boot_state.c`：
  4 KiB 一个槽、两个槽（共 8 KiB）、key=value 文本 + crc32=%08x、
  不足补 '#'、最后一字节强制 '\n'；CRC-32 算的是 crc32= 行之前的全部字节。

boot_delay_s 取值：auto = 跟随 boot.img 里的清单默认（不覆盖）；数字 = 倒计时秒数；
0 = 永不倒计时（开机会一直停在菜单等按键）。

用法（供 caihong-boot 调用，也可直接跑）：
  caihong-kshim status [--short]
  caihong-kshim set android|linux [--delay auto|0..600] [--no-reboot]
  caihong-kshim verify
  caihong-kshim selftest
"""
import argparse
import os
import re
import subprocess
import sys
import zlib

LABEL = "ARMADA_BOOT"
SLOT = 4096
SLOTS = 2
FILE_BYTES = SLOT * SLOTS
HEADER = "# KShimC State Block v1\n"
TMP_MNT = "/run/caihong-kshim/boot"
BY_PARTLABEL = "/dev/disk/by-partlabel"
MAX_DELAY = 600


def die(msg, code=1):
    print("caihong-kshim: %s" % msg, file=sys.stderr)
    sys.exit(code)


def find_part():
    p = os.path.join(BY_PARTLABEL, LABEL)
    if os.path.exists(p):
        return p
    r = subprocess.run(["lsblk", "-rpno", "PATH,PARTLABEL"], capture_output=True, text=True)
    for line in (r.stdout or "").splitlines():
        cols = line.split()
        if len(cols) >= 2 and cols[1] == LABEL:
            return cols[0]
    return None


def format_slot(seq, target, language="zh", delay="auto",
                last_target="none", last_linux_system="",
                last_linux_version="", wallpaper=""):
    body = (HEADER + "version=1\n" + "seq=%d\n" % seq +
            "language=%s\n" % language +
            "default_target=%s\n" % target +
            "last_target=%s\n" % last_target +
            "boot_delay_s=%s\n" % delay +
            "last_linux_system=%s\n" % last_linux_system +
            "last_linux_version=%s\n" % last_linux_version +
            "wallpaper=%s\n" % wallpaper).encode("ascii")
    crc = zlib.crc32(body) & 0xFFFFFFFF
    out = body + ("crc32=%08x\n" % crc).encode("ascii")
    if len(out) >= SLOT:
        die("单槽溢出（%d 字节）" % len(out))
    slot = out + b"#" * (SLOT - len(out))
    return slot[: SLOT - 1] + b"\n"


def slot_seq(slot):
    idx = slot.rfind(b"crc32=")
    if idx < 0:
        return None
    try:
        want = int(slot[idx + 6: idx + 14].decode("ascii"), 16)
    except (ValueError, UnicodeDecodeError):
        return None
    if zlib.crc32(slot[:idx]) & 0xFFFFFFFF != want:
        return None
    m = re.search(rb"(?m)^seq=(\d+)$", slot)
    return int(m.group(1)) if m else None


def slot_values(blob, i):
    """把一个槽的 key=value 拆成 dict（忽略补位的 '#' 与 crc32 行）。"""
    text = blob[i * SLOT:(i + 1) * SLOT].decode("ascii", "replace")
    out = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k and k != "crc32":
            out[k] = v.strip()
    return out


def read_state(path):
    try:
        with open(path, "rb") as f:
            blob = f.read(FILE_BYTES + 1)
    except OSError:
        return None
    return blob if len(blob) == FILE_BYTES else None


def active_slot(blob):
    best = (-1, -1)
    for i in range(SLOTS):
        s = slot_seq(blob[i * SLOT:(i + 1) * SLOT])
        if s is not None and s > best[0]:
            best = (s, i)
    return best


def current_values(path):
    blob = read_state(path)
    if not blob:
        return {}
    seq, idx = active_slot(blob)
    if idx < 0:
        return {}
    vals = slot_values(blob, idx)
    vals.setdefault("seq", str(seq))
    return vals


def write_state(path, target, delay=None):
    """写非活动槽（seq 递增），delay=None 时沿用当前槽的值。"""
    blob = read_state(path)
    seqs = []
    if blob:
        for i in range(SLOTS):
            s = slot_seq(blob[i * SLOT:(i + 1) * SLOT])
            if s is not None:
                seqs.append((s, i))
    seqs.sort()
    next_seq = (seqs[-1][0] + 1) if seqs else 1
    active = seqs[-1][1] if seqs else -1
    wslot = 1 if active == 0 else 0

    cur = slot_values(blob, active) if (blob and active >= 0) else {}
    if delay is None:
        delay = cur.get("boot_delay_s") or "auto"
    slot = format_slot(next_seq, target,
                       language=cur.get("language") or "zh",
                       delay=delay,
                       last_target=cur.get("last_target") or "none",
                       last_linux_system=cur.get("last_linux_system", ""),
                       last_linux_version=cur.get("last_linux_version", ""),
                       wallpaper=cur.get("wallpaper", ""))

    if blob:
        out = bytearray(blob)
    else:
        out = bytearray(b"#" * FILE_BYTES)
        for i in range(SLOTS):
            out[(i + 1) * SLOT - 1] = 0x0A
    out[wslot * SLOT:(wslot + 1) * SLOT] = slot

    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(bytes(out))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    d = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)

    back = read_state(path)
    if not back or slot_seq(back[wslot * SLOT:(wslot + 1) * SLOT]) != next_seq:
        die("写入后回读校验失败")
    return next_seq, wslot


def state_path():
    """返回 (state 文件路径, 需要卸载的挂载点或 None)。"""
    if os.path.ismount("/boot") and os.path.isdir("/boot/kshim"):
        return os.path.join("/boot", "kshim", "state.env"), None
    dev = find_part()
    if not dev:
        die("找不到 %s 分区，且 /boot 也不是它" % LABEL)
    os.makedirs(TMP_MNT, exist_ok=True)
    if not os.path.ismount(TMP_MNT):
        subprocess.run(["mount", "-o", "rw", dev, TMP_MNT], check=False)
        if not os.path.ismount(TMP_MNT):
            die("挂不上 %s 到 %s" % (dev, TMP_MNT))
    kdir = os.path.join(TMP_MNT, "kshim")
    os.makedirs(kdir, exist_ok=True)
    return os.path.join(kdir, "state.env"), TMP_MNT


def cmd_status(a):
    short = getattr(a, "short", False)
    dev = find_part()
    if not dev:
        if short:
            print("default=manifest delay=auto seq=0")
            return 1
        print("分区      : （没有 ARMADA_BOOT，说明还是 v1 布局）")
        return 0
    try:
        path, mnt = state_path()
    except SystemExit:
        if short:
            print("default=? delay=? seq=?")
        return 2
    try:
        vals = current_values(path)
        if short:
            print("default=%s delay=%s seq=%s" % (
                vals.get("default_target", "manifest"),
                vals.get("boot_delay_s", "auto"),
                vals.get("seq", "0")))
        else:
            print("分区      : %s" % dev)
            print("state.env : %s" % path)
            print("默认启动项: %s" % vals.get("default_target", "（未设置，交给菜单）"))
            print("启动延迟  : %s" % vals.get("boot_delay_s", "auto"))
            print("上次目标  : %s" % vals.get("last_target", "none"))
            print("seq       : %s" % vals.get("seq", "0"))
    finally:
        if mnt:
            subprocess.run(["umount", mnt], check=False)
    return 0


def cmd_set(a):
    delay = a.delay
    if delay != "auto":
        if not re.fullmatch(r"\d{1,3}", delay or "") or int(delay) > MAX_DELAY:
            die("--delay 只接受 auto 或 0..%d" % MAX_DELAY)
        delay = str(int(delay))
        if delay == "0":
            print("caihong-kshim: 注意 boot_delay_s=0 表示永不倒计时，"
                  "开机会一直停在菜单等按键", file=sys.stderr)

    path, mnt = state_path()
    try:
        seq, slot = write_state(path, a.target, delay)
        subprocess.run(["sync"], check=False)
        print("已写入 %s：default_target=%s boot_delay_s=%s seq=%d slot=%d" % (
            path, a.target, delay, seq, slot))
    finally:
        if mnt:
            subprocess.run(["umount", mnt], check=False)

    if not a.no_reboot:
        subprocess.run(["sync"], check=False)
        subprocess.run(["systemctl", "reboot"], check=False)
    return 0


def cmd_verify(_a):
    path, mnt = state_path()
    ok = True
    try:
        blob = read_state(path)
        if not blob:
            print("state.env 不存在或不是 %d 字节" % FILE_BYTES)
            return 1
        for i in range(SLOTS):
            s = slot_seq(blob[i * SLOT:(i + 1) * SLOT])
            print("slot%d     : %s" % (i, ("seq=%d" % s) if s is not None else "CRC/格式异常"))
            if s is None:
                ok = False
        vals = current_values(path)
        print("活动槽    : default_target=%s boot_delay_s=%s" % (
            vals.get("default_target", "?"), vals.get("boot_delay_s", "?")))
        root = os.path.dirname(os.path.dirname(path))
        systems = os.path.join(root, "kshim", "systems")
        found = []
        if os.path.isdir(systems):
            for d in sorted(os.listdir(systems)):
                conf = os.path.join(systems, d, "entries.conf")
                if os.path.isfile(conf) and os.path.getsize(conf) > 0:
                    found.append(d)
        if found:
            print("系统清单  : %s" % ", ".join(found))
        else:
            print("系统清单  : 缺失（没有 kshim/systems/*/entries.conf）")
            ok = False
    finally:
        if mnt:
            subprocess.run(["umount", mnt], check=False)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def cmd_selftest(_a):
    import tempfile
    import shutil
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "state.env")
        s1 = write_state(p, "linux", "5")
        s2 = write_state(p, "android", None)
        blob = read_state(p)
        vals = current_values(p)
        ok = (s1[1] != s2[1]
              and len(blob) == FILE_BYTES
              and all(slot_seq(blob[i * SLOT:(i + 1) * SLOT]) for i in range(SLOTS))
              and vals.get("default_target") == "android"
              and vals.get("boot_delay_s") == "5"
              and s2[0] == s1[0] + 1)
        print("selftest:", "PASS" if ok else "FAIL",
              "(seq %d->%d, slot %d->%d, target=%s, delay=%s)" % (
                  s1[0], s2[0], s1[1], s2[1],
                  vals.get("default_target"), vals.get("boot_delay_s")))
        return 0 if ok else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(prog="caihong-kshim", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("status", help="查看当前默认启动项")
    p.add_argument("--short", action="store_true", help="单行 key=value，给 caihong-boot 解析")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("set", help="把默认启动项设为 android / linux")
    p.add_argument("target", choices=["android", "linux"])
    p.add_argument("--delay", default="auto",
                   help="auto 或 0..600 秒；默认沿用当前值")
    p.add_argument("--no-reboot", action="store_true")
    p.set_defaults(func=cmd_set)
    sub.add_parser("verify", help="校验两槽 CRC 与系统清单").set_defaults(func=cmd_verify)
    sub.add_parser("selftest", help="离线自检 state.env 编解码").set_defaults(func=cmd_selftest)
    a = ap.parse_args()
    if a.func in (cmd_set, cmd_status, cmd_verify) and os.geteuid() != 0:
        die("需要 root")
    sys.exit(a.func(a) or 0)


if __name__ == "__main__":
    main()
