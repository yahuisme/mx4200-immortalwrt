# Linksys MX4200 / MX4300 / HomeWRK 首次刷机与升级

**已安装本项目固件？** [日常升级](#4-登录与日常升级)只需 `sysupgrade.bin`。

首次安装：

- [MX4200 / MX4300](#2-mx4200--mx4300-安装)：原厂后台刷 `factory.bin`，再用 LuCI 刷 `sysupgrade.bin`。
- [HomeWRK](#3-homewrk-安装)：拆机接 TTL，通过 U 盘或 TFTP 启动临时系统，再用 LuCI 安装。

## 1. 下载固件

> [!WARNING]
> MX4200 v1、v2 的 `factory.bin` 型号标识都是 `MX4200`。不要依赖原厂后台判断版本，上传前核对文件名中的 `linksys_mx4200v1` 或 `linksys_mx4200v2`，不可混刷。
>
> 部分贴有 HomeWRK 标签的设备实际是 MX4300，请先根据原厂后台或原厂启动信息[核对机型](https://openwrt.org/toh/linksys/mx4300#before_installation)。临时系统显示的机型由镜像决定，不能用来识别硬件。机型不明时不要改启动设置或刷机。

首次安装从 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases) 下载同一次发布的两个文件：本机的 `squashfs-sysupgrade.bin` 和下表最后一列的文件。

| 机型（点击查看步骤） | 发布组 | 文件名包含 | 首次安装文件 |
| --- | --- | --- | --- |
| [MX4200 v1](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v1` | `squashfs-factory.bin` |
| [MX4200 v2](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v2` | `squashfs-factory.bin` |
| [MX4300](#2-mx4200--mx4300-安装) | MX4300 | `linksys_mx4300` | `squashfs-factory.bin` |
| [HomeWRK](#3-homewrk-安装) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` |

### 校验文件

在下载目录打开 PowerShell，将 `文件名` 换成实际名称（含扩展名）：

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\文件名'
```

逐个比对 `Hash` 和发布页同名文件的 SHA-256，忽略大小写。不一致请重新下载。**校验失败不要强刷，刷写期间不要断电。**

首次安装前拔掉 WAN 网线，电脑关闭 Wi-Fi，直连 LAN 口，自动获取 IP 和 DNS（TFTP 时临时改为静态 IP）。

## 2. MX4200 / MX4300 安装

### 原厂网页刷入

1. 登录原厂后台（通常是 `192.168.1.1`，打不开就查有线网卡的默认网关）。
2. 点击页面底部 **CA → Connectivity / 连接**。找不到上传入口时，访问 `https://路由器IP/fwupdate.html`。
3. 上传本机的 `squashfs-factory.bin`，点 **Start / 开始**，等待重启。

### 用 LuCI 升级另一分区

1. 电脑重新获取 IP 后，登录 `192.168.10.1`（`root`，密码留空）。在 **状态 → 概览** 核对机型和固件版本，不符就停止。
2. 在 **系统 → 备份 / 升级** 上传同机型的 `squashfs-sysupgrade.bin`。
3. **取消「保留配置」**。如有「升级当前分区」，不要勾选。默认覆盖另一分区的系统。
4. 校验通过再确认，重启后[登录正式系统](#4-登录与日常升级)。

## 3. HomeWRK 安装

> [!TIP]
> **免拆机救援**：已设置 U 盘优先启动且 U-Boot 正常时，拔掉 WAN 网线，断电插入[启动 U 盘](#制作启动-u-盘)再通电。临时系统启动成功后，直接[网页安装正式固件](#网页安装正式固件)。

### 准备工具

准备 Windows 电脑、网线、3.3V USB-TTL 及驱动，下载 [PuTTY 中文版](https://github.com/larryli/putty/releases/latest)。保存本页以便离线复制命令。

显示文件扩展名，确认临时镜像文件名中含 `linksys_homewrk`，以 `initramfs-uImage.itb` 结尾。无需解压或转换。

- **U 盘（推荐）**：空 U 盘和 [Rufus 便携版](https://rufus.ie/zh/)，保存 U 盘优先启动设置，日后可免拆机救援。
- **TFTP**：[Tftpd64](https://github.com/PJO2/tftpd64/releases/)，仅本次从网络启动，无需 U 盘，不改启动顺序。

### 接线与 PuTTY 设置

1. 路由器断电后拆机。
2. 对照[串口说明](https://openwrt.org/toh/linksys/mx4300#serial)找到白色六针插座的第 1 针（GND）。下图第 1 针在左，方向不明不要接线。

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

路由器暂不通电。接好串口后，只选一种方式：

- [方式一：U 盘（推荐）](#方式一u-盘推荐)
- [方式二：TFTP](#方式二tftp)

以下命令只在原厂 U-Boot 中执行。**逐条复制，不带换行。** 核对回显再按回车，结果符合预期且提示符返回后再继续。丢字或意外报错就停止。

### 方式一：U 盘（推荐）

#### 制作启动 U 盘

> [!WARNING]
> 写入会清空整个 U 盘。核对型号和容量，勿选电脑硬盘。

1. 将临时镜像的副本改名为 `initramfs.img`。
2. 插入 U 盘，以管理员身份打开 Rufus，选中该盘。
3. 按 **Alt＋M** 切换「忽略启动标记」；若状态显示关闭，再按一次，确认已开启。
4. 选 `initramfs.img`，点「开始」。若询问写入方式，选 **DD 镜像模式**。写完后 Windows 提示格式化时点「取消」。

#### 设置 U 盘优先启动

保存后每次开机先尝试 U 盘；未插盘则启动内部系统。只用可信 U 盘。

打开 PuTTY 串口，将启动 U 盘插入路由器，用原装电源通电。看到 `Hit any key to stop autoboot` 时按键进入 **U-Boot 命令行**（不是 SSH）。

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

从串口确认已自动从 U 盘启动临时系统。读取失败或回到原系统时，不要刷写。成功后跳过 TFTP，直接[网页安装正式固件](#网页安装正式固件)。

### 方式二：TFTP

新建 `C:\tftp`，只把临时镜像复制进去，改名为 `initramfs-uImage.itb`。

#### 电脑有线网卡

暂时关闭 VPN 和虚拟网卡，手动设置有线网卡的 IPv4：

```text
IP 地址：  192.168.1.10
子网掩码： 255.255.255.0
默认网关： 留空
DNS：      留空
```

#### Tftpd64

- `Current Directory`：`C:\tftp`
- `Server interfaces`：`192.168.1.10`
- 防火墙弹窗：允许 Tftpd64 通过专用网络。

#### 启动临时系统

1. 打开 PuTTY 串口，保持 Tftpd64 运行。路由器不插 U 盘，用原装电源通电。
2. 看到 `Hit any key to stop autoboot` 时按回车，确认进入原厂 U-Boot（通常为 `IPQ807x#`）。

**① 设置临时 IP 并下载镜像。** 不要执行 `saveenv`。

```text
setenv ipaddr 192.168.1.1
```

```text
setenv serverip 192.168.1.10
```

```text
tftpboot 0x44000000 initramfs-uImage.itb
```

**② 核对传输结果**

- Tftpd64 请求名：`initramfs-uImage.itb`
- 串口加载地址：`0x44000000`
- `Bytes transferred`：与文件属性中「大小」的字节数一致

**三项都相符且已返回 U-Boot 提示符，才执行下条命令。** [下载失败或一直显示 T？](#遇到问题)

```text
bootm 0x44000000
```

**③ 从串口确认临时系统启动成功。** 启动失败或回到原系统时不要刷写。

关闭 Tftpd64，将有线网卡改回自动获取 IP 和 DNS，直接[网页安装正式固件](#网页安装正式固件)。

### 网页安装正式固件

1. 电脑接 LAN，自动获取 IP 后登录 `192.168.1.1`（`root`，密码留空）。
2. 在 **状态 → 概览** 确认机型为 `Linksys HomeWRK`，版本与发布页标注的官方稳定版一致；无法确认就停止。
3. 仅 U 盘方式：**拔出 U 盘**，避免重启时再次进入临时系统。
4. 在 **系统 → 备份 / 升级** 上传 HomeWRK 的 `squashfs-sysupgrade.bin`，无需 `factory.ubi`。
5. **取消「保留配置」**，校验通过再确认。等待自动重启，期间不要断电。

重启完成后，若网页还在等待重连，直接打开下方正式系统地址。

### 遇到问题

<details>
<summary>TFTP 超时、传输不完整或不支持 tftpboot</summary>

**不要执行 `bootm`。** 若一直显示 `T`，先检查网线、Tftpd64 目录、网卡地址和防火墙设置。

如需改用 U 盘：

1. 若仍在传输，先中止。等回到 U-Boot 提示符后再断电。
2. 关闭 Tftpd64，将有线网卡改回自动获取 IP 和 DNS。
3. 用原始 `initramfs-uImage.itb` 按[方式一](#方式一u-盘推荐)制作启动 U 盘。

</details>

## 4. 登录与日常升级

首次安装或不保留配置升级后，电脑重新获取 IP，登录 `192.168.10.1`（`root`，初始密码留空）。先设置管理员和 Wi-Fi 密码，再接回 WAN。

**日常升级**

1. 从 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases) 下载对应机型和硬件版本的 `sysupgrade.bin` 并[校验文件](#校验文件)。
2. 在 **系统 → 备份 / 升级** 备份配置，再上传固件。
3. 建议取消「保留配置」，尤其是从稳定版迁移到 Snapshot 时。取消后，管理地址、密码和 Wi-Fi 将恢复为[默认设置](README.md#默认设置)。
4. 校验通过再确认，等待自动重启，期间不要断电。

---

[MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2) · [MX4300](https://openwrt.org/toh/linksys/mx4300) · [HomeWRK 上游安装说明](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)
