# MX4200 / MX4300 / HomeWRK ImmortalWrt

正式固件跟随 [ImmortalWrt 最新官方 Snapshot 源码](https://github.com/immortalwrt/immortalwrt/tree/master)，支持 Linksys MX4200v1、MX4200v2、MX4300 和 HomeWRK。

## 固件下载

在 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases) 按机型和硬件版本下载，不可混刷：

- **MX4200**：MX4200v1、MX4200v2
- **MX4300**：MX4300、HomeWRK

| 文件名后缀 | 用途 |
| --- | --- |
| `factory.bin` | MX4200v1/v2、MX4300 从原厂后台首次刷入 |
| `factory.ubi` | HomeWRK 命令行写入，按下方教程安装无需下载 |
| `sysupgrade.bin` | LuCI 安装正式固件或日常升级 |
| `initramfs-uImage.itb` | HomeWRK 的官方稳定版原版临时系统，从 U 盘启动，不写入闪存 |

**首次安装：[Linksys 刷机教程](linksys-first-flash.md)**

- **MX4200v1/v2、MX4300：原厂后台刷入 `factory.bin`，再进 LuCI 刷入 `sysupgrade.bin`。**
- **HomeWRK：拆机接 TTL，从 U 盘启动 `initramfs-uImage.itb`，再用 `192.168.1.1` 的 LuCI 刷入 `sysupgrade.bin`。**

## 功能与应用

预装中文 LuCI、Aurora 主题和以下应用：

| 应用 | 功能 |
| --- | --- |
| [HomeProxy](https://github.com/immortalwrt/homeproxy) | 基于 sing-box-tiny 的代理客户端 |
| Aurora 配置 | 主题设置 |
| 高级重启 | MX4200v1/v2、MX4300 支持双分区切换，HomeWRK 不支持 |
| CPU 性能 | 调节 CPU 调频策略 |
| 网络唤醒 | 唤醒局域网设备 |
| 网页终端 | 在浏览器中使用终端 |

HomeProxy、简体中文包和 `sing-box-tiny` 与 `ttyd` 一样，从 ImmortalWrt 官方 feed 随固件编译。无需另加软件源；官方 Snapshot 源提供更新且依赖兼容时，可在 **系统 → 软件包** 单独升级。内核模块随固件更新，不建议批量升级。使用 HomeProxy 前，请添加节点或导入订阅，再选择节点。

从旧版固件保留配置升级时，如 Direct 出站节点设置了目标地址或端口覆盖，请先移除该设置；官方 sing-box 已不支持这些出站字段。

Aurora 主题和配置插件使用 [Aurora 项目签名的 APK](https://github.com/eamonxg/luci-theme-aurora)，可在 **系统 → 软件包** 更新。保留配置升级不会重写 Aurora 设置，但主题自身迁移可能重置偏好，升级前建议备份。

## 默认设置

以下设置在首次安装或不保留配置升级后生效。

- 管理地址：`192.168.10.1`
- 登录：`root`，初始密码留空；首次登录后请设置管理员密码
- 主机名随型号设置，时区为 `Asia/Hong_Kong`
- Wi-Fi 名称：MX4200v1/v2 为 `MX4200`；MX4300、HomeWRK 为 `MX4300`
- Wi-Fi 密码：`12345678`

| 项目 | 2.4 GHz | 5 GHz 低段 | 5 GHz 高段 |
| --- | --- | --- | --- |
| 状态 | 开启 | 关闭 | 开启 |
| 信道 | 11 | 48 | 149 |
| 配置功率 | 23 dBm | 25 dBm | 25 dBm |

默认 Wi-Fi 加密为 WPA2-PSK（CCMP）。表中三频预设（区域 `US`）只在首启识别到完整布局时应用；否则请在 LuCI 手动调整。晚识别的无线设备新建接入点时，仍使用对应机型的默认名称。保留配置升级不覆盖已保存的设置。

## 构建与发布

正式固件包含四项 [ath11k 回移补丁](scripts/ath11k-patches/README.md)和一项 [ttyd 兼容补丁](https://github.com/tsl0922/ttyd/pull/1589)。HomeWRK 临时系统取自最新官方稳定版，原样发布，不加补丁。

每日构建四个机型，也可在 [Actions](https://github.com/yahuisme/mx4200-immortalwrt/actions/workflows/MX4200.yml) 手动运行。每组仅保留最新正式发布。
