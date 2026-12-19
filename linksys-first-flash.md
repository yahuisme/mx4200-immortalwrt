# Linksys MX4200 / MX4300 / HomeWRK 首次刷机与升级

- **MX4200 / MX4300**：原厂后台刷 `factory.bin`，再用 LuCI 刷 `sysupgrade.bin`。
- **HomeWRK**：首次拆机接 TTL，从 U 盘启动临时系统，再用 LuCI 安装。
- **已装本项目固件**：[日常升级](#4-登录与日常升级)只需 `sysupgrade.bin`。

## 1. 下载固件

> [!WARNING]
> MX4200 v1、v2 不能混刷。部分贴有 HomeWRK 标签的设备实际是 MX4300，请先[核对机型](https://openwrt.org/toh/linksys/mx4300#before_installation)。机型不明时不要改启动设置或刷机。

首次安装从 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases) 下载同一次发布的两个文件：本机的 `squashfs-sysupgrade.bin` 和下表最后一列的文件。

| 机型（点击查看步骤） | 发布组 | 文件名包含 | 首次安装文件 |
| --- | --- | --- | --- |
| [MX4200 v1](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v1` | `squashfs-factory.bin` |
| [MX4200 v2](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v2` | `squashfs-factory.bin` |
| [MX4300](#2-mx4200--mx4300-安装) | MX4300 | `linksys_mx4300` | `squashfs-factory.bin` |
| [HomeWRK](#3-homewrk-安装) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` |

电脑关闭 Wi-Fi，直连 LAN 口，自动获取 IP 和 DNS。拔掉 WAN 网线。**校验失败不要强刷，刷写期间不要断电。**

## 2. MX4200 / MX4300 安装

### 原厂网页刷入

1. 登录原厂后台（通常是 `192.168.1.1`，打不开就查有线网卡的默认网关）。
2. 点击页面底部 **CA → Connectivity / 连接**。找不到上传入口时，访问 `https://路由器IP/fwupdate.html`。
3. 上传本机的 `squashfs-factory.bin`，点 **Start / 开始**，等待重启。

### 用 LuCI 升级另一分区

1. 电脑重新获取 IP 后，登录 `192.168.10.1`（`root`，密码留空）。
2. 在 **系统 → 备份 / 升级** 上传同机型的 `squashfs-sysupgrade.bin`。
3. **取消「保留配置」**。如有「升级当前分区」，不要勾选。默认覆盖另一分区的系统。
4. 校验通过再确认，重启后[登录正式系统](#4-登录与日常升级)。

## 3. HomeWRK 安装

> [!TIP]
> **免拆机救援**：已设置 U 盘优先启动且 U-Boot 正常时，拔掉 WAN 网线，断电插入[启动 U 盘](#制作启动-u-盘)再通电。成功启动临时系统后，直接[网页安装正式固件](#网页安装正式固件)。

首次安装准备 Windows 电脑、网线、空 U 盘和 3.3V USB-TTL 及驱动。下载 [Tabby](https://github.com/Eugeny/tabby/releases/latest)（Windows x64 选 `…-portable-x64.zip`，解压后运行 `Tabby.exe`）和 [Rufus 便携版](https://rufus.ie/zh/)，保存本页以便离线复制命令。

### 制作启动 U 盘

> [!WARNING]
> 写入会清空整个 U 盘。核对型号和容量，勿选电脑硬盘。

1. 显示文件扩展名，将 `initramfs-uImage.itb` 改名为 `initramfs.img`，不解压、不转换。
2. 插入 U 盘，以管理员身份打开 Rufus，选中该盘。
3. 按 **Alt＋M** 切换「忽略启动标记」；若状态显示关闭，再按一次，确认已开启。
4. 选 `initramfs.img`，点「开始」。若询问写入方式，选 **DD 镜像模式**。写完后 Windows 提示格式化时点「取消」。

### 接线与串口设置

拔掉 WAN 网线，路由器断电后拆机。对照[串口说明](https://openwrt.org/toh/linksys/mx4300#serial)确认白色六针插座的第 1 针（GND）。下图第 1 针在左，方向不明不要接线。

**只接下图三根线，使用 3.3V TTL。不接 VCC，不用 5V TTL 或 RS-232。**

```text
从左到右：  第1针   第2针   第3针   第4针
路由器：    GND     TX      空      RX
TTL 接线：  GND     RX      不接    TX
```

插入 USB-TTL，在 Windows「设备管理器 → 端口」查看 COM 号（如 `COM3`）。

在 Tabby 打开「设置 → 配置和连接 → 新建 → 新配置」，选择「串口连接」（Serial connection）。

- **通用**：设备选实际 COM 号，波特率填 `115200`。输入、输出模式和换行设置保持默认。
- **高级设置**：数据位数 `8`，停止位 `1`，奇偶校验选「无」。关闭所有流控开关（RTS/CTS、XON、XOFF、Xany）。

保存配置，鼠标移到该配置上，点击 ▶ 打开串口。

### 设置 U 盘优先启动

保存后每次开机先尝试 U 盘；未插盘则启动内部系统。只用可信 U 盘。

保持串口连接，将启动 U 盘插入路由器，用原装电源通电。看到 `Hit any key to stop autoboot` 时按键进入 **U-Boot 命令行**（不是 SSH）。

**逐条复制，不带换行。** 核对回显再按回车，结果符合预期且提示符返回后再继续。丢字或意外报错就停止。

**① 检查原设置**

```text
printenv bootcmd bootusb
```

首次查询须同时看到 `bootcmd=bootipq` 和 `"bootusb" not defined`。已有其他设置或环境校验失败时，停止操作。

**② 设置并复查**

```text
setenv bootusb 'usb start && usbboot 44000000 0 && bootm 44000000'
```

```text
setenv bootcmd 'run bootusb; bootipq'
```

```text
printenv bootcmd bootusb
```

第二次查询应显示以下两行（无需输入）：

- `bootcmd=run bootusb; bootipq`
- `bootusb=usb start && usbboot 44000000 0 && bootm 44000000`

**③ 两行完全一致才保存。** 保存期间不要断电，保存失败不要重启。

```text
saveenv
```

确认保存成功后，保持 U 盘插入，执行下条命令。重启时不要按键。

```text
reset
```

从串口确认已自动从 U 盘启动临时系统。读取失败或回到原系统时，不要刷写。

### 网页安装正式固件

1. 电脑接 LAN，自动获取 IP 后登录 `192.168.1.1`（`root`，密码留空）。
2. 在 **状态 → 概览** 确认机型为 `Linksys HomeWRK`，版本与发布页标注的官方稳定版一致；无法确认就停止。
3. **拔出 U 盘**，避免重启时再次进入临时系统。
4. 在 **系统 → 备份 / 升级** 上传 HomeWRK 的 `squashfs-sysupgrade.bin`，无需 `factory.ubi`。
5. **取消「保留配置」**，校验通过再确认。等待自动重启，期间不要断电。

重启完成后，若网页还在等待重连，直接打开下方正式系统地址。

## 4. 登录与日常升级

电脑重新获取 IP 后，登录 `192.168.10.1`（`root`，初始密码留空），先设置管理员和 Wi-Fi 密码，再接回 WAN。[默认设置](README.md#默认设置)

**日常升级**

1. 在 **系统 → 备份 / 升级** 备份配置，上传对应机型和硬件版本的 `sysupgrade.bin`。
2. 建议取消「保留配置」，尤其是从稳定版迁移到 Snapshot 时。管理地址、密码和 Wi-Fi 设置将重置。
3. 校验通过再确认，等待自动重启，期间不要断电。

---

[MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2) · [MX4300](https://openwrt.org/toh/linksys/mx4300) · [HomeWRK 上游安装说明](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)