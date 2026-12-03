# packaging/ — caihong 拆包工程

## 目录约定

```
packaging/
├─ map.tsv                    路径前缀 -> 包名（P0 产物，最长前缀优先）
├─ lists/<pkg>.lst           CI 从镜像里抽的文件清单（自动生成，进 git 便于 review 与 diff）
└─ <pkg>/
   ├─ DEBIAN/{control,postinst,prerm}  包元数据（手写）
   ├─ tree/                 手写的文件树，直接对应 /（如 tuned 配置）
   └─ VERSION               可选，覆盖全局版本（内核包用）
```

## 三个关键决定

1. **二进制不进 git。** `lists/<pkg>.lst` 只记路径，真文件由 CI 从参考镜像
   （release 里的 rootfs sparse img）挂载后拷出。理由：811 个传感器数据 + 1,309 个
   模块 + 107 个固件，进 git 会让仓库膨胀且每次内核升级都是几十 MB 新二进制。
2. **`tree/` 只放镜像里没有的东西。** 目前只有 `caihong-platform` 的 tuned profile。
   镜像里已有的文件一律走 `lists/`，避免两份来源打架。
3. **`DEBIAN/conffiles` 自动生成。** 组装时扫 `staging/<pkg>/etc/` 生成，不手维。
   手维迟早会跟文件清单脱节，`dpkg -i` 会因为 conffiles 点不存在的文件而失败。

## 出包

`.github/workflows/p1-debs.yml`：挂载镜像 → 分类 → `split_lists.py` 生成 lists →
`make_tree.py` 组装 `staging/<pkg>` → `dpkg-deb --root-owner-group --build`。
产物在 artifact `caihong-debs`。

## 待办

- P1：`caihong-platform` 先落地并验证。
- P1.5：`caihong-kernel` 的 `kernel.json`（启动镜像 SHA256）要等启动镜像成为产物后补。
- P3：`caihong-kde` 的首次登录服务、divert 三处文件替换。
- P4：拆出 `caihong-apt` 仓（deb + 索引 + keyring），此仓只存源码与包描述。
