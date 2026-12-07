#!/usr/bin/env python3
"""一次性补丁：控制中心文案从 v1（写 boot_a / dtbo_a）切到 v2（改开机菜单默认项）。

逐条替换，每条都要求在上两个文件里各出现且只出现一次：
  - 出现 0 次但新串已在  → 视为已打过，跳过（幂等）
  - 出现 0 次且新串也不在 → 直接 fail，别让构建绿着漏改
  - 出现多次            → 直接 fail，说明匹配串选得太宽
"""
import sys

TARGETS = [
    "packaging/caihong-control-center/tree/usr/local/bin/caihong-control-center-adw",
    "packaging/caihong-control-center/tree/usr/local/bin/caihong-control-center",
]

PAIRS = [
    # ---- 当前状态分组
    ("title='当前启动槽',", "title='当前启动状态',"),
    ("description='切换只改 boot_a / dtbo_a 的内容，不动分区表')",
     "description='切换只改开机菜单的默认项，不动 boot_a / dtbo_a')"),
    ("Adw.ActionRow(title='boot_a')", "Adw.ActionRow(title='当前状态')"),

    # ---- 两个切换行
    ("subtitle='写入 Android 的 boot 与 dtbo，然后重启')",
     "subtitle='把开机菜单默认项设为 Android，然后重启')"),
    ("subtitle='重新写入 Linux boot 并清空 dtbo_a，然后重启')",
     "subtitle='把开机菜单默认项设为 Linux，然后重启')"),

    # ---- 诊断与救援
    ("description='只读比对与本地回退，都不会重启设备')",
     "description='只读校验与救援预检，都不会重启设备')"),
    ("title='校验当前槽',", "title='校验 state.env',"),
    ("subtitle='比对 boot_a 与 /bootstore 里记录的 sha256')",
     "subtitle='校验 state.env 两槽 CRC（v2）或比对 boot_a sha256（v1）')"),
    ("title='回滚到切换前',", "title='恢复原厂 boot（救援）',"),
    ("subtitle='把 boot_a 换回上次切换前的内容，下次开机生效')",
     "subtitle='预检能不能用 /bootstore 的原厂镜像还原 boot_a；真正写入要手动执行')"),
    ("Gtk.Button(label='回滚')", "Gtk.Button(label='预检')"),

    # ---- 备份分组重命名为救援副本
    ("title='Android 备份',", "title='原厂镜像（救援副本）',"),
    ("description='没有这两个备份就回不去 Android。文件会移到 /bootstore')",
     "description='kShimC 出问题时用它恢复原厂 boot_a。文件会移到 /bootstore')"),

    # ---- 确认弹窗正文
    ("'会把 /bootstore 里的 Android boot 与 dtbo 写回分区，然后立即重启。'",
     "'会把开机菜单默认项设为 Android，然后立即重启。'"),
    ("'写入过程中断电可能让设备进不了系统。',", "'boot_a / dtbo_a 不会被写。',"),
    ("'会重新写入 Linux boot 并清空 dtbo_a，然后立即重启。',",
     "'会把开机菜单默认项设为 Linux，然后立即重启。boot_a / dtbo_a 不会被写。',"),

    # ---- 回滚按钮改成 to-stock 预检
    ("'回滚到切换前？',", "'恢复原厂 boot？',"),
    ("'会把 boot_a 换回上次切换前的内容。不重启，下次开机生效。',",
     "'会预检能不能用 /bootstore 的原厂镜像还原 boot_a。只读，不写分区。',"),
    (
        """            '回滚',
            lambda: ctl_async_root([BOOTCTL, 'rollback'],
                                   lambda ok, t: self.toast(
                                       '已回滚，下次开机生效' if ok
                                       else f'回滚失败: {t.strip()[:160]}')))""",
        """            '预检',
            self._rescue_check)""",
    ),
]

# 新方法的插入锚点是上一步刚写进去的那行，所以单独处理。
ANCHOR = "            self._rescue_check)\n"

METHOD = '''
    def _rescue_check(self):
        try:
            r = subprocess.run([BOOTCTL, 'to-stock'], capture_output=True,
                               text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as exc:
            self.toast(f'预检失败：{exc}')
            return
        out = ((r.stdout or '') + (r.stderr or '')).strip()
        first = (out.splitlines() or ['已预检'])[0][:160]
        self.toast(('预检通过：' + first) if r.returncode == 0
                   else f'预检失败：{first}')
'''


def main():
    for path in TARGETS:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        applied, skipped = 0, 0
        for old, new in PAIRS:
            n = text.count(old)
            if n == 1:
                text = text.replace(old, new)
                applied += 1
            elif n == 0 and new in text:
                skipped += 1
            else:
                head = old.splitlines()[0][:70]
                print(f"FAIL {path}: 命中 {n} 处（期望 1）: {head}", file=sys.stderr)
                return 1

        if "def _rescue_check(self)" not in text:
            n = text.count(ANCHOR)
            if n != 1:
                print(f"FAIL {path}: 方法插入锚点命中 {n} 处", file=sys.stderr)
                return 1
            text = text.replace(ANCHOR, ANCHOR + METHOD, 1)
            applied += 1
        else:
            skipped += 1

        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"OK {path}: 新写入 {applied} 条，已存在跳过 {skipped} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
