# Linksys 首次刷机教程

## 1. 下载固件

> [!WARNING]
> MX4200 要区分 v1 / v2。部分贴有 HomeWRK 标签的设备实际是 MX4300，请先[辨识机型](https://openwrt.org/toh/linksys/mx4300#before_installation)。机型不明时不要改启动设置或刷机。校验失败不要强刷，刷写期间不要断电。

在 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases) 按下表选机型，下载两个文件：表中的首次启动文件和同机型的 `squashfs-sysupgrade.bin`。

| 机型 | 发布组 | 文件名包含 | 首次启动文件 |
| --- | --- | --- | --- |
| MX4200 v1 | MX4200 | `linksys_mx4200v1` | `squashfs-factory.bin` |
| MX4200 v2 | MX4200 | `linksys_mx4200v2` | `squashfs-factory.bin` |
| MX4300 | MX4300 | `linksys_mx4300` | `squashfs-factory.bin` |
| HomeWRK | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` |

- **MX4200 / MX4300**：[原厂后台刷入，再用 LuCI 升级](#2-mx4200--mx4300-安装)。
- **HomeWRK**：[拆机接 TTL，从 U 盘启动后用 LuCI 安装](#3-homewrk-安装)。无需下载 `factory.ubi`。

## 2. MX4200 / MX4300 安装

### 原厂后台刷入

1. 拔掉 WAN 网线，电脑直连 LAN 口。关闭 Wi-Fi，有线网卡自动获取 IP 和 DNS。
2. 登录原厂后台（通常是 `192.168.1.1`，打不开就查有线网卡的默认网关）。
3. 点击页面底部 **CA → Connectivity / 连接**。找不到上传入口时，访问 `https://路由器IP/fwupdate.html`。
4. 上传本机的 `squashfs-factory.bin`，点击 **Start / 开始**，等待重启。

### 用 LuCI 升级另一分区

这次升级默认覆盖另一分区的原有系统。

1. 电脑重新获取 IP 后，打开 `192.168.10.1`，用 `root` 登录，密码留空。
2. 在 **系统 → 备份 / 升级 → 刷写新的固件** 上传同机型的 `squashfs-sysupgrade.bin`。
3. **取消勾选「保留配置」**。若有「升级当前分区」，也不要勾选。
4. 校验通过后确认升级，重启后直接[登录正式系统](#4-登录与日常升级)。

## 3. HomeWRK 安装

**已设置 U 盘优先启动，需救砖**：拔掉 WAN 网线，断电插入[启动 U 盘](#制作启动-u-盘)后通电。若 U-Boot 正常且成功从 U 盘启动，直接[网页安装正式固件](#网页安装正式固件)，无需拆机。

首次安装准备 Windows 电脑、网线、可清空的 U 盘、3.3V USB-TTL 及驱动。下载 [PuTTY 中文版](https://github.com/larryli/putty/releases/latest) 和 [Rufus 便携版](https://rufus.ie/zh/)，提前保存本页，方便离线复制命令。

### 制作启动 U 盘

> [!WARNING]
> 写入会清空整个 U 盘，核对型号和容量，别选电脑硬盘。写完后若 Windows 提示格式化，点「取消」。

1. 在资源管理器显示文件扩展名，将 HomeWRK 的 `initramfs-uImage.itb` 改名为 `initramfs.img`，不解压、不转换。
2. 插入 U 盘，以管理员身份打开 Rufus，在「设备」中选中该 U 盘。
3. 按 **Alt＋M** 切换「忽略启动标记」。若显示已关闭，再按一次，确认已开启。
4. 选择 `initramfs.img`，点击「开始」。若询问写入方式，选 **DD 镜像模式**，确认清空并等待完成。

### 接线与串口设置

拔掉 WAN 网线，路由器断电后拆机。对照[串口说明](https://openwrt.org/toh/linksys/mx4300#serial)确认白色六针插座的第 1 针（GND）。下图第 1 针在左，方向不明不要接线。

**只接下图三根线，使用 3.3V TTL。不接 VCC，不用 5V TTL 或 RS-232。**

```text
从左到右：  第1针   第2针   第3针   第4针
路由器：    GND     TX      空      RX
TTL 接线：  GND     RX      不接    TX
```

插入 USB-TTL，在「设备管理器 → 端口」查看 COM 号，设置 PuTTY：

```text
连接类型：串口（Serial）
串口：实际 COM 号，例如 COM3
速度：115200
数据位：8
停止位：1
校验：无（None）
流控：无（None）
```

### 设置 U 盘优先启动

保存后每次开机都会先尝试从 U 盘启动，未插盘时从内部闪存启动。不要接入不可信的启动盘。

打开 PuTTY 串口，将启动 U 盘插入路由器，用原装电源通电。看到 `Hit any key to stop autoboot` 时按键进入 **U-Boot 命令行**（不是 SSH）。

**逐条复制，不要整段粘贴。** 每次只复制一条，不带换行。核对回显再按回车，确认结果符合预期且提示符重新出现后再继续。丢字或出现意外报错，立即停止。

先查原设置：

```text
printenv bootcmd bootusb
```

仅当同时显示 `bootcmd=bootipq` 和 `"bootusb" not defined` 时继续。后者表示尚未设置 `bootusb`，**只有第一次查询时才正常**。若已有其他设置或环境校验失败，不要覆盖。

```text
setenv bootusb 'usb start && usbboot 44000000 0 && bootm 44000000'
```

```text
setenv bootcmd 'run bootusb; bootipq'
```

```text
printenv bootcmd bootusb
```

核对两行输出（不要输入）：

- `bootcmd=run bootusb; bootipq`
- `bootusb=usb start && usbboot 44000000 0 && bootm 44000000`

**两项完全一致才保存。保存期间不要断电，保存失败不要重启。**

```text
saveenv
```

确认保存成功后，保持 U 盘插入，执行下条命令重启。这次不要按键中断启动。

```text
reset
```

从串口确认已自动从 U 盘启动临时系统。读取失败或回到原系统时，不要刷写。

### 网页安装正式固件

1. 电脑直连 LAN 口，关闭 Wi-Fi，有线网卡自动获取 IP 和 DNS。
2. 打开 `192.168.1.1`，用 `root` 登录，密码留空。
3. 在 **状态 → 概览** 确认机型为 `Linksys HomeWRK`，版本与发布页标注的 ImmortalWrt 官方稳定版一致。无法确认时停止。
4. **现在拔出 U 盘**。临时系统在内存中运行，不拔盘会再次从 U 盘启动。
5. 在 **系统 → 备份 / 升级 → 刷写新的固件** 上传 **HomeWRK** 的 `squashfs-sysupgrade.bin`。
6. **取消勾选「保留配置」**，校验通过后确认刷写，等待自动重启，期间不要断电。
7. 重启完成后，原网页可能一直等待重连。无需等它跳转，按下方步骤登录正式系统。

## 4. 登录与日常升级

电脑重新获取 IP 后，手动打开 `192.168.10.1`，用 `root` 登录，初始密码留空。先设置管理员密码和 Wi-Fi 密码，再接回 WAN 网线。[其他默认设置](README.md#默认设置)

日常升级只需对应机型和硬件版本的 `sysupgrade.bin`：

1. 在 **系统 → 备份 / 升级** 下载配置备份，再上传固件。
2. 建议取消勾选「保留配置」，尤其是从稳定版迁移到 Snapshot 时。**这会重置管理地址、登录密码和 Wi-Fi 设置。**
3. 校验通过后确认升级，等待重启，期间不要断电。

## 参考

[MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2) · [MX4300](https://openwrt.org/toh/linksys/mx4300) · [HomeWRK 上游安装说明](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)
