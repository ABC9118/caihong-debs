# packaging/ — caihong 拆包工程

一个目录一个 deb，目录名就是包名。构建入口只有一个：`.github/workflows/build-debs.yml`。

## 目录约定

```
packaging/
├─ map.tsv                路径前缀 → 包名（给 p0-classify 用，最长前缀优先，未命中归 caihong-platform）
├─ overrides.tsv          线上镜像里被改写过的 apt 包文件 → 由哪个 caihong 包接管（Replaces）
├─ exclude.txt            明确不要进任何 caihong 包的路径（发行版地盘）
└─ <pkg>/
   ├─ DEBIAN/{control,postinst,prerm}   包元数据（手写，Version 会被 CI 覆盖）
   ├─ VERSION                           可选，覆盖全局版本（目前只有 caihong-kernel 用）
   └─ tree/                             映射到 / 的文件树（手写）
```

## 出包模型

镜像里的设备文件已经被 `caihong-*` 包拥有，所以不能靠"无主文件"重建。装配线做的是：

1. 取参考镜像（release 里的 rootfs sparse img），挂载到 `/mnt/root`；
2. 每个包先铺 `tree/`，再按镜像里 `var/lib/dpkg/info/<pkg>.list` 把文件抽回来，最后再铺一次 `tree/`（tree 覆盖）；
3. 跨包去重：同一路径若出现在多个包，保留 `tree/` 的属主，其余包里删掉；去重后仍重复直接构建失败；
4. `dpkg-deb -Zzstd -z9` 出包，建签名 APT 树，发 release `apt-0.YYYYMMDD.N`。

两条不能改回去的硬约束：

- **抽文件不能递归。** `.list` 里有目录项，递归会把整棵 `/usr/share` 抽进来（`caihong-im` 变 1.1 GB 就是这么来的）。用的是 `rsync -a --no-recursive --files-from=`。
- **同一路径只能有一个属主。** 加文件前先 `grep` 一遍别处有没有同名路径。历史上 `caihong-display-mode` 同时在 platform 和 tools-qt 的 tree 里，靠装配线的去重才没炸，现在已经在仓库层删掉了。

## tree 与镜像的分工

- `tree/` 是**新打包的唯一事实来源**：手写的脚本、配置、desktop 放这里，进 git，可 review、可 diff。
- 已经不存在的旧做法：`lists/<pkg>.lst` 与从公开 URL 拉文件（那套是 P0 阶段从镜像里回抽二进制的产物，现已全部落进 `tree/` 或由装配线现抽）。**仓库里不许出现外链下载**——构建必须只依赖本仓内容。

## 版本

`DEBIAN/control` 里的 `Version` 只是占位，构建时统一 `sed` 成 `0.YYYYMMDD.N`（N 是当天第几个 release）。`caihong-kernel` 例外，它读 `VERSION` 里的 `x.y.z-g<sha>-dirty` 拼成 `x.y.z+git<sha>.N`。

## 依赖规则

- `Architecture: all`：纯 Python / 纯配置 / 纯 desktop 的包。
- `Architecture: arm64`：含编译产物或从镜像抽回来的设备二进制。
- 依赖写"缺了就跑不起来"的：库、解释器绑定、gir。**不写** `libqt6widgets6` 这类 `python3-pyqt6` 已经带上的间接依赖。
- 包挪文件时同步改三处：新包 `Replaces/Breaks` 旧包、旧包 Description、`map.tsv` 归属。少一处就是一次 `dpkg` overwrite。
