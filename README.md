# MX4200 / MX4300 / HomeWRK ImmortalWrt

正式固件基于 [ImmortalWrt 官方 Snapshot 源码](https://github.com/immortalwrt/immortalwrt/tree/master)，支持 Linksys MX4200v1/v2、MX4300 和 HomeWRK。

## 固件下载

[下载固件](https://github.com/yahuisme/mx4200-immortalwrt/releases) · **[首次刷机](linksys-first-flash.md)** · [日常升级](linksys-first-flash.md#4-登录与日常升级)

MX4200v1/v2 在 **MX4200** 发布组，MX4300 和 HomeWRK 在 **MX4300** 发布组。按机型和硬件版本选包，不可混刷。

| 文件名后缀 | 用途 |
| --- | --- |
| `factory.bin` | MX4200v1/v2、MX4300 从原厂后台首次刷入 |
| `factory.ubi` | HomeWRK 专用 UBI 镜像，不用于 LuCI，按教程安装无需下载 |
| `sysupgrade.bin` | LuCI 安装正式固件或日常升级 |
| `initramfs-uImage.itb` | HomeWRK 临时系统（官方稳定版原始镜像），通过 [U 盘或 TFTP](linksys-first-flash.md#3-homewrk-安装)启动 |

## 功能与应用

预装中文 LuCI、Aurora 主题和以下应用：

| 应用 | 功能 |
| --- | --- |
| [HomeProxy](https://github.com/yahuisme/packages/tree/main/luci-app-homeproxy) | 基于 sing-box-tiny 的代理客户端 |
| Aurora 配置 | 主题设置 |
| 高级重启 | 在 LuCI 切换固件分区，支持 MX4200v1/v2、MX4300；HomeWRK 不支持 |
| CPU 性能 | 调节 CPU 调频策略 |
| 网络唤醒 | 唤醒局域网设备 |
| 网页终端 | 在浏览器中使用终端 |

Aurora 主题和配置插件可通过 [Aurora 项目的签名 APK 源](https://github.com/eamonxg/luci-theme-aurora)更新。

## 默认设置

以下设置在首次安装或不保留配置升级后生效。

- 管理地址：`192.168.10.1`
- 登录：`root`，初始密码留空；首次登录后请设置管理员密码
- 路由器本机 TCP 默认使用 BBR
- Wi-Fi 名称：MX4200v1/v2 为 `MX4200`；MX4300、HomeWRK 为 `MX4300`
- Wi-Fi 密码：`12345678`

| 项目 | 2.4 GHz | 5 GHz 低段 | 5 GHz 高段 |
| --- | --- | --- | --- |
| 状态 | 开启 | 关闭 | 开启 |
| 信道 | 11 | 48 | 149 |
| 配置功率 | 23 dBm | 25 dBm | 25 dBm |

默认 Wi-Fi 加密为 WPA2-PSK（CCMP）。三频预设（区域 `US`）仅在首启识别到完整布局时应用，否则可在 LuCI 手动调整。

## 构建与发布

正式固件包含 [ath11k 回移补丁](scripts/ath11k-patches/README.md)和 [ttyd 兼容补丁](https://github.com/tsl0922/ttyd/pull/1589)。

每日构建四个机型，也可在 [Actions](https://github.com/yahuisme/mx4200-immortalwrt/actions/workflows/MX4200.yml) 手动运行。每组仅保留最新正式发布。
