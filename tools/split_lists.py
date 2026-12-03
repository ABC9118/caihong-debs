#!/usr/bin/env python3
"""把 unowned-ours.txt 按 packaging/map.tsv 拆成 packaging/lists/<pkg>.lst

用法： ./tools/split_lists.py [unowned-ours.txt]

两个表的列序不同，别弄反：
  packaging/map.tsv      包名<TAB>路径前缀
  packaging/exclude.txt  路径前缀<TAB>必须保留的子串（可省略）

语义：带 keep 的规则 = “这个前缀下，只有含 keep 的留下，其余丢掉”。
      如 `/etc/systemd/\tcaihong` → 只保留 caihong 的单元，丢弃 default.target 等发行版软链。
"""
import collections
import pathlib
import sys

DEFAULT_INPUT = "unowned-ours.txt"


def read_rows(path: pathlib.Path):
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        rows.append([c.strip() for c in line.split("\t")])
    return rows


def main() -> int:
    src = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INPUT)
    if not src.is_file():
        print(f"ERROR: 找不到 {src}", file=sys.stderr)
        return 2

    map_rules = []
    for cols in read_rows(pathlib.Path("packaging/map.tsv")):
        if len(cols) >= 2 and cols[0] and cols[1].startswith("/"):
            map_rules.append((cols[1], cols[0]))
    map_rules.sort(key=lambda x: -len(x[0]))
    if not map_rules:
        print("::error::map.tsv 没解析出任何规则（列序应为 包名<TAB>路径前缀）", file=sys.stderr)
        return 1

    ex_rules = []
    for cols in read_rows(pathlib.Path("packaging/exclude.txt")):
        if cols and cols[0].startswith("/"):
            ex_rules.append((cols[0], cols[1] if len(cols) > 1 else ""))

    def excluded(path: str) -> bool:
        for prefix, keep in ex_rules:
            if path.startswith(prefix) and (not keep or keep not in path):
                return True
        return False

    groups = collections.defaultdict(list)
    dropped = []
    for path in src.read_text().split():
        if excluded(path):
            dropped.append(path)
            continue
        pkg = "caihong-platform"
        for prefix, name in map_rules:
            if path.startswith(prefix):
                pkg = name
                break
        groups[pkg].append(path)

    out = pathlib.Path("packaging/lists")
    out.mkdir(parents=True, exist_ok=True)
    for pkg, items in sorted(groups.items()):
        target = out / f"{pkg}.lst"
        target.write_text("\n".join(sorted(items)) + "\n")
        print(f"{len(items):5d}  {target}")

    total = sum(len(v) for v in groups.values())
    print(f"共 {len(map_rules)} 条前缀规则；合计 {total} 条 -> {len(groups)} 个包，排除 {len(dropped)} 条系统级配置")
    for p in sorted(dropped):
        print(f"  - {p}")
    for prefix, keep in ex_rules:
        kept = [p for p in src.read_text().split() if p.startswith(prefix) and (keep and keep in p)]
        if keep and not kept:
            print(f"::warning::前缀 {prefix} 下没有一条命中保留串 {keep}，规则可能写反了")
    if len(groups) == 1:
        print("::warning::只分出了 1 个包，map.tsv 很可能没生效")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
