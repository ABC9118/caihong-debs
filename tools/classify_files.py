#!/usr/bin/env python3
"""列出 rootfs 里不属于任何发行版包的文件

输出 TSV：归属包<TAB>路径<TAB>类型
  类型: f 普通文件；l:<指向> 符号链接

用法： ./tools/classify_files.py <rootfs 挂载点> > manifest.tsv

为什么带类型：update-alternatives 会在 /usr/bin、/usr/lib 下造大量软链（sudo、
libblas.so.3 ...），这些软链不在任何 .list 里，但真文件属于包，必须当伪类排掉。
只靠路径文本分不出软链，只能在这里 lstat 时就标出来。
"""
import os
import pathlib
import sys

PSEUDO = (
    "/proc", "/sys", "/dev", "/run", "/tmp",
    "/var/lib/dpkg", "/var/cache/apt", "/var/log",
    "/home/ubuntu/.cache",
)


def load_owned(root: pathlib.Path) -> dict:
    owned = {}
    info = root / "var/lib/dpkg/info"
    if not info.is_dir():
        print(f"WARN: {info} 不存在，所有文件都会被当成无主", file=sys.stderr)
        return owned
    for lst in info.glob("*.list"):
        pkg = lst.name[:-5].split(":", 1)[0]
        try:
            text = lst.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("/"):
                owned[line] = pkg
    return owned


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = pathlib.Path(sys.argv[1]).resolve()
    if not root.is_dir():
        print(f"ERROR: {root} 不是目录", file=sys.stderr)
        return 2

    owned = load_owned(root)
    print(f"# 已知包文件数: {len(owned)}", file=sys.stderr)

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = "/" + os.path.relpath(dirpath, root).replace(".", "").lstrip("/")
        if rel_dir != "/" and rel_dir.startswith(PSEUDO):
            dirnames[:] = []
            continue
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = "/" + os.path.relpath(full, root)
            if os.path.islink(full):
                try:
                    target = os.readlink(full)
                except OSError:
                    target = "?"
                kind = f"l:{target}"
            else:
                kind = "f"
            print(f"{owned.get(rel, '-')}\t{rel}\t{kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
