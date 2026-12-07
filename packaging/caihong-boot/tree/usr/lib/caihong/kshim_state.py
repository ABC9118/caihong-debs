#!/usr/bin/env python3
"""caihong kShimC 状态写入器（Linux 侧）。

切换系统 = 改 ARMADA_BOOT 分区里 kshim/state.env 的 default_target，
再由开机菜单接管。boot_a / dtbo_a 一个字节都不动。

state.env 格式来自 kShimC `boot/vendor/kshim/src/core/boot_state.c`：
  4 KiB 一个槽、两个槽（共 8 KiB）、key=value 文本 + crc32=%08x、
  不足补 '#'、最后一字节强制 '\n'；CRC-32 算的是 crc32= 行之前的全部字节。

用法（供 caihong-switch 调用，也可直接跑）：
  caihong-kshim status
  caihong-kshim set android|linux [--no-reboot]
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


def format_slot(seq, target, language="zh"):
    body = (HEADER + "version=1\n" + "seq=%d\n" % seq +
            "language=%s\n" % language +
            "default_target=%s\n" % target +
            "last_target=none\n" +
            "boot_delay_s=auto\n" +
            "last_linux_system=\n" +
            "last_linux_version=\n" +
            "wallpaper=\n").encode("ascii")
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


def read_state(path):
    try:
        with open(path, "rb") as f:
            blob = f.read(FILE_BYTES + 1)
    except OSError:
        return None
    return blob if len(blob) == FILE_BYTES else None


def write_state(path, target):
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

    if blob:
        out = bytearray(blob)
    else:
        out = bytearray(b"#" * FILE_BYTES)
        for i in range(SLOTS):
            out[(i + 1) * SLOT - 1] = 0x0A
    out[wslot * SLOT:(wslot + 1) * SLOT] = format_slot(next_seq, target)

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


def current_target(path):
    blob = read_state(path)
    if not blob:
        return None
    best = (-1, -1)
    for i in range(SLOTS):
        s = slot_seq(blob[i * SLOT:(i + 1) * SLOT])
        if s is not None and s > best[0]:
            best = (s, i)
    if best[1] < 0:
        return None
    text = blob[best[1] * SLOT:(best[1] + 1) * SLOT].decode("ascii", "replace")
    m = re.search(r"(?m)^default_target=(\w+)$", text)
    return m.group(1) if m else None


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


def cmd_status(_a):
    dev = find_part()
    print("分区      : %s" % (dev or "（没有 ARMADA_BOOT，说明还是 v1 布局）"))
    try:
        path, mnt = state_path()
    except SystemExit:
        return
    try:
        tgt = current_target(path)
        print("state.env : %s" % path)
        print("默认启动项: %s" % (tgt or "（未设置，交给菜单）"))
    finally:
        if mnt:
            subprocess.run(["umount", mnt], check=False)


def cmd_set(a):
    path, mnt = state_path()
    try:
        seq, slot = write_state(path, a.target)
        subprocess.run(["sync"], check=False)
        print("已写入 %s：default_target=%s seq=%d slot=%d" % (path, a.target, seq, slot))
    finally:
        if mnt:
            subprocess.run(["umount", mnt], check=False)
    if not a.no_reboot:
        subprocess.run(["sync"], check=False)
        subprocess.run(["systemctl", "reboot"], check=False)


def cmd_selftest(_a):
    import tempfile
    d = tempfile.mkdtemp()
    p = os.path.join(d, "state.env")
    s1 = write_state(p, "linux")
    s2 = write_state(p, "android")
    blob = read_state(p)
    ok = (s1[1] != s2[1]
          and len(blob) == FILE_BYTES
          and all(slot_seq(blob[i * SLOT:(i + 1) * SLOT]) for i in range(SLOTS))
          and current_target(p) == "android"
          and s2[0] == s1[0] + 1)
    print("selftest:", "PASS" if ok else "FAIL",
          "(seq %d->%d, slot %d->%d, target=%s)" % (s1[0], s2[0], s1[1], s2[1], current_target(p)))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(prog="caihong-kshim", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="查看当前默认启动项").set_defaults(func=cmd_status)
    p = sub.add_parser("set", help="把默认启动项设为 android / linux")
    p.add_argument("target", choices=["android", "linux"])
    p.add_argument("--no-reboot", action="store_true")
    p.set_defaults(func=cmd_set)
    sub.add_parser("selftest", help="离线自检 state.env 编解码").set_defaults(func=cmd_selftest)
    a = ap.parse_args()
    if a.func in (cmd_set, cmd_status) and os.geteuid() != 0:
        die("需要 root")
    sys.exit(a.func(a) or 0)


if __name__ == "__main__":
    main()
