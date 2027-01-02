# MX4200 / MX4300 / HomeWRK ImmortalWrt

简体中文 | [English](README.en.md)

适用于 Linksys MX4200 v1、MX4200 v2、MX4300 和 HomeWRK。正式固件基于 [ImmortalWrt 官方 Snapshot 源码](https://github.com/immortalwrt/immortalwrt/tree/master)（`master` 分支）。

## 固件下载

[下载固件](https://github.com/yahuisme/mx4200-immortalwrt/releases) · **[首次刷机](linksys-first-flash.md)** · [日常升级](linksys-first-flash.md#日常升级) · [HomeWRK U 盘救援](linksys-first-flash.md#u-盘救援)

按机型和硬件版本核对文件名。首装下载同次发布的两个文件，日常升级只需 `squashfs-sysupgrade.bin`。

| 机型 | 发布组 | 机型标识 | 首装文件（按使用顺序） |
| --- | --- | --- | --- |
| [MX4200 v1](linksys-first-flash.md#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v1` | `factory.bin` → `sysupgrade.bin` |
| [MX4200 v2](linksys-first-flash.md#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v2` | `factory.bin` → `sysupgrade.bin` |
| [MX4300](linksys-first-flash.md#2-mx4200--mx4300-安装) | MX4300 | `linksys_mx4300` | `factory.bin` → `sysupgrade.bin` |
| [HomeWRK](linksys-first-flash.md#3-homewrk-安装) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` → `sysupgrade.bin` |

HomeWRK 首装需拆机接 TTL。部分贴有 HomeWRK 标签的设备实际为 MX4300，请先核对原厂后台或启动日志。**不要向 LuCI 上传 `factory.ubi`。**

## 固件特性

- MX4200 v1 / v2 和 MX4300 升级时默认写入另一分区。
- 路由器本机 TCP 默认使用 BBR 拥塞控制。
- 预装中文 LuCI 和 Aurora 主题。

## 预装应用

| 应用 | 功能 |
| --- | --- |
| [EasyMesh](https://github.com/yahuisme/packages/tree/main/luci-app-easymesh) | 配置主路由和子路由，查看回程连接，默认关闭 |
| [EasyProxy](https://github.com/yahuisme/packages/tree/main/luci-app-easyproxy) | 管理代理连接，内置 sing-box-tiny，需自行配置 |
| 高级重启 | MX4200 v1 / v2 和 MX4300 可切换启动分区；HomeWRK 不支持在原生 LuCI 中切换 |
| CPU 性能 | 调整 CPU 调频策略 |
| Aurora 配置 | 调整主题和界面设置 |
| 网页终端 | 在浏览器中使用命令行 |
| 网络唤醒 | 远程唤醒局域网设备 |

Aurora 主题、配置应用和中文包可通过 [Aurora 项目的签名 APK 源](https://github.com/eamonxg/luci-theme-aurora)更新。

## 默认设置

适用于全新安装或不保留配置的升级。首次登录请设置管理员密码并修改 Wi-Fi 密码。

- 管理地址：[192.168.10.1](http://192.168.10.1/)
- 登录账号：`root`，初始密码留空
- Wi-Fi 密码：`12345678`
- Wi-Fi 名称：MX4200 v1 / v2 为 `MX4200`，MX4300 和 HomeWRK 为 `MX4300`

首次启动时检测到全部三个频段才会应用下表预设。请按当地法规调整区域（默认 `US`）。功率为配置值，非实测值。

| 项目 | 2.4 GHz | 5 GHz 低段 | 5 GHz 高段 |
| --- | --- | --- | --- |
| 状态 | 开启 | 关闭 | 开启 |
| 加密 | WPA2-PSK（CCMP） | WPA2-PSK（CCMP） | WPA2-PSK（CCMP） |
| 信道 | 11 | 48 | 149 |
| 配置功率 | 25 dBm | 25 dBm | 25 dBm |

## 构建与发布

每日构建，也可手动运行 [Actions](https://github.com/yahuisme/mx4200-immortalwrt/actions/workflows/MX4200.yml)。每个发布组仅保留最新一版固件，构建记录保留 30 天。

[ath11k 回移补丁](scripts/ath11k-patches/README.md) · [ttyd 兼容补丁](https://github.com/immortalwrt/packages/blob/master/utils/ttyd/patches/110-run-libuv-loop-directly.patch)（[上游提案](https://github.com/tsl0922/ttyd/pull/1589)） · [ARM64 构建环境](docker/README.md)
