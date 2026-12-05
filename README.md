# caihong-debs

一加平板 Pro（caihong / OPD2404 / SM8650）的 Ubuntu 26.04 设备 deb 包仓。

镜像仓是 [`ABC9118/OnePlus-Pad-Pro-DualBoot`](https://github.com/ABC9118/OnePlus-Pad-Pro-DualBoot)：那边出 rootfs 与 boot.img，这边出 deb 和签名 APT 仓库，两条产线通过 release tag 对接。

## 怎么出包

Actions → `build-debs` → Run workflow。产物：

- release `apt-0.YYYYMMDD.N`，内含全部 deb + `caihong-apt-repo-<ver>.tar.zst` + `SHA256SUMS.debs`
- `stable` 分支（在线 apt 源用）

设备上装：

```sh
curl -L -C - -O https://github.com/ABC9118/caihong-debs/releases/download/apt-0.YYYYMMDD.N/caihong-apt-repo-0.YYYYMMDD.N.tar.zst
sudo mkdir -p /opt/caihong/repo && sudo tar --zstd -xf caihong-apt-repo-0.YYYYMMDD.N.tar.zst -C /opt/caihong/repo
sudo caihong-apt-setup local && sudo apt update && sudo apt full-upgrade
```

## 布局

```
packaging/<pkg>/{DEBIAN,tree}   一个目录一个 deb，见 packaging/README.md
packaging/map.tsv               路径 → 包的归属表
tools/                          P0 阶段的分类/拆表脚本（镜像侧用）
```

## 规矩

1. **二进制不进 git。** 体积大的设备文件由装配线从参考镜像现抽。
2. **仓库里不放外链下载。** 曾经用 `ops/sync.cmd` 从公开 URL 拉控制中心，那套已经删了；改代码就改仓库里的文件。
3. **同一路径只能有一个属主**，装配线会因跨包重复直接失败。
4. **改了包内容就改 Description**，否则 `apt show` 说的是谎话。
