#!/usr/bin/env python3
"""按 packaging/lists/<pkg>.lst 从 rootfs 抽文件，加上 DEBIAN/ 与 tree/，组装 staging/<pkg>

用法： ./tools/make_tree.py <rootfs 挂载点> <输出目录，如 staging>

规则：
  - DEBIAN/ 整份拷入（必须有 control，否则跳过该目录）
  - lists/<pkg>.lst 里的路径逐个从 rootfs 拷入，保留软链与权限
  - tree/ 覆盖在最后（手写文件优先）
  - DEBIAN/conffiles 自动生成：只收 /etc 下的普通文件，软链不算
    （dpkg 对 conffile 要求是 plain file，扫到软链会报 “not a plain file” 并忽略）
"""
import os
import pathlib
import shutil
import sys


def copy_path(src: pathlib.Path, dst: pathlib.Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        elif dst.parent.exists() and dst.is_dir():
            shutil.rmtree(dst)
        dst.symlink_to(os.readlink(src))
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    root = pathlib.Path(sys.argv[1]).resolve()
    outdir = pathlib.Path(sys.argv[2]).resolve()
    base = pathlib.Path("packaging")

    total_missing = 0
    for pkgdir in sorted(base.iterdir()):
        if not pkgdir.is_dir() or not (pkgdir / "DEBIAN" / "control").is_file():
            continue
        pkg = pkgdir.name
        st = outdir / pkg
        if st.exists():
            shutil.rmtree(st)
        st.mkdir(parents=True)

        shutil.copytree(pkgdir / "DEBIAN", st / "DEBIAN")

        copied = 0
        missing = 0
        lst = base / "lists" / f"{pkg}.lst"
        if lst.is_file():
            for line in lst.read_text().splitlines():
                rel = line.strip()
                if not rel:
                    continue
                src = root / rel.lstrip("/")
                if not (src.exists() or src.is_symlink()):
                    missing += 1
                    continue
                copy_path(src, st / rel.lstrip("/"))
                copied += 1

        tree = pkgdir / "tree"
        if tree.is_dir():
            for dirpath, _, files in os.walk(tree):
                for name in files:
                    src = pathlib.Path(dirpath) / name
                    copy_path(src, st / src.relative_to(tree))
                    copied += 1

        etc = st / "etc"
        conffiles = []
        if etc.is_dir():
            for dirpath, _, files in os.walk(etc):
                for name in files:
                    full = pathlib.Path(dirpath) / name
                    if full.is_symlink() or not full.is_file():
                        continue
                    conffiles.append("/" + str(full.relative_to(st)))
            if conffiles:
                (st / "DEBIAN" / "conffiles").write_text("\n".join(sorted(conffiles)) + "\n")

        total_missing += missing
        print(f"{pkg:24s} 拷入 {copied:5d}  缺失 {missing:3d}  conffiles {len(conffiles):3d}")

    if total_missing:
        print(f"::warning::共 {total_missing} 个路径在镜像里不存在")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
