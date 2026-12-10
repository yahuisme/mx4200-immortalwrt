# ath11k 回移补丁

适用于 MX4200v1/v2、MX4300 和 HomeWRK 正式固件。不改 Q6、无线内存模式或 RX 环大小；HomeWRK 的 USB 启动镜像保持官方原版。

- `990` · [OpenWrt #24254](https://github.com/openwrt/openwrt/pull/24254)：为各 RXDMA 环独立缓存页片段，覆盖普通接收和监控状态缓冲，不改中断处理。
- `991` · [OpenWrt #26866](https://github.com/openwrt/openwrt/pull/26866)：仅关闭 802.11s Mesh 接口的发端 A-MSDU 聚合，用于改善与 MT7996 的互通，不影响普通 AP。
- `992` · [OpenWrt #25520](https://github.com/openwrt/openwrt/pull/25520)（`70884abbf63c`）：拒绝同一射频跨 BSS 的重复站点地址。跨 BSS 切换需先清除旧关联，不影响不同射频。
- `993` · [OpenWrt #24713](https://github.com/openwrt/openwrt/pull/24713)：用 `kmalloc` 分配 CE 接收缓冲，与 `990` 不同路径。

补丁在原生 ath11k 补丁之后应用，顺序与输入校验见[构建脚本](../ath11k_backports.py)。本项目尚未验证实机内存收益或 Mesh 互通改善。
