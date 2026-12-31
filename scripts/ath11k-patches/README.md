# ath11k 回移补丁

仅用于 MX4200 v1 / v2、MX4300 和 HomeWRK 的正式固件。HomeWRK 通过 U 盘或 TFTP 启动的临时系统使用官方原版镜像。

| 编号 | 用途 | 来源 |
| --- | --- | --- |
| `990` | 为每个 RXDMA 环单独缓存页片段，覆盖普通接收和监控状态缓冲，不改中断处理 | [OpenWrt #24254](https://github.com/openwrt/openwrt/pull/24254) |
| `991` | 仅关闭 802.11s Mesh 接口的发送端 A-MSDU 聚合，用于改善与 MT7996 的互通，不影响普通 AP | [OpenWrt #26866](https://github.com/openwrt/openwrt/pull/26866) |
| `992` | 拒绝同一射频跨 BSS 的重复站点地址。同一射频内切换 BSS 前需先清除旧关联，不影响不同射频 | [OpenWrt #25520](https://github.com/openwrt/openwrt/pull/25520)（`70884abbf63c`） |
| `993` | 用 `kmalloc` 分配 CE 接收缓冲，与 `990` 处理的接收路径不同 | [OpenWrt #24713](https://github.com/openwrt/openwrt/pull/24713) |
| `994` | 首次启用监听模式时才填充专用接收缓冲，重复启用时复用已有缓冲 | [OpenWrt #27480](https://github.com/openwrt/openwrt/pull/27480) |
| `995` | 内核管理的总内存不超过 512 MiB 时缩小 TX 完成、REO 目的、RXDMA 补充和监听状态环。超过该阈值时沿用原尺寸 | [OpenWrt #27483](https://github.com/openwrt/openwrt/pull/27483) |
| `996` | 无线固件恢复后，通知 hostapd 解除普通 AP 的客户端关联，让客户端重连，避免显示已连接却无法收发数据 | [OpenWrt #28002](https://github.com/openwrt/openwrt/pull/28002)（`46183b07d267`），本项目适配 |
| `997` | 将 DFS 信道可用性检查（CAC）的默认值和更长的规则值限制为 10 秒。保留更短的值、雷达处理和命中后的禁用计时；10 秒可能低于当地法规要求 | [SBE1V1K `973`](https://github.com/yahuisme/sbe1v1k-immortalwrt/commit/5f597f8ac70d185e9c7589138ad95d600b1a1ef5) |

补丁在原生 ath11k 补丁之后应用，顺序与输入校验见[构建脚本](../ath11k_backports.py)。

`996` 依赖默认开启的 `disassoc_low_ack=1`，不处理 Mesh 或 P2P GO。普通接口启停不触发该通知。

这些补丁不修改 Q6 或无线固件内存模式。小环可减少内存占用，但也可能降低突发流量下的缓冲能力。实际内存收益、吞吐和 Mesh 互通效果仍需实机验证。
