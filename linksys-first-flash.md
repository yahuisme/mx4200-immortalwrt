# Linksys MX4200 / MX4300 / HomeWRK 首次刷机与升级

简体中文 | [English](linksys-first-flash.en.md)

| 设备状态 | 操作 |
| --- | --- |
| MX4200 v1 / v2 或 MX4300 原厂系统 | [原厂网页安装，再用 LuCI 升级](#2-mx4200--mx4300-安装) |
| MX4200 v1 / v2 或 MX4300 无法启动 | [双分区救援](#双分区救援) |
| HomeWRK 首次安装 | [拆机接 TTL，选择 U 盘或 TFTP](#3-homewrk-安装) |
| HomeWRK 已设 U 盘优先启动，U-Boot 正常 | [U 盘救援](#u-盘救援) |
| 已用本项目固件，能登录 LuCI | [日常升级](#日常升级)，只需 `sysupgrade.bin` |

## 1. 下载固件

> [!WARNING]
> **先确认机型和硬件版本。** MX4200 v1 和 v2 的 `factory.bin` 都标为 `MX4200`，原厂后台不一定能识别错版。请按机身硬件版本核对文件名中的 `linksys_mx4200v1` 或 `linksys_mx4200v2`。
>
> 部分贴有 HomeWRK 标签的设备实际为 MX4300。请根据原厂后台或原厂启动信息[核对机型](https://openwrt.org/toh/linksys/mx4300#before_installation)，不要用临时系统显示的机型判断硬件。无法确认时，不要改启动设置或刷写。

从[发布页](https://github.com/yahuisme/mx4200-immortalwrt/releases)下载本机的 `squashfs-sysupgrade.bin`。首装或 U 盘救援还需下表最后一列的文件，须来自同次发布。逐个核对机型标识。

| 机型 | 发布组 | 机型标识 | 首装或救援另需 |
| --- | --- | --- | --- |
| [MX4200 v1](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v1` | `squashfs-factory.bin` |
| [MX4200 v2](#2-mx4200--mx4300-安装) | MX4200 | `linksys_mx4200v2` | `squashfs-factory.bin` |
| [MX4300](#2-mx4200--mx4300-安装) | MX4300 | `linksys_mx4300` | `squashfs-factory.bin` |
| [HomeWRK](#3-homewrk-安装) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` |

HomeWRK 的 `initramfs-uImage.itb` 是官方稳定版临时系统，只在内存中运行。本指南不使用 `factory.ubi`，不要将它上传到 LuCI。

### 校验文件

在下载目录打开 PowerShell，将 `文件名` 换成实际名称（含扩展名）：

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\文件名'
```

将每个 `Hash` 与发布页 **Assets** 中同名文件的 SHA-256 比对，忽略大小写。不符或无法核对时，停止操作。

**首次安装和 U 盘救援重刷均不保留配置。** 先保存需要的设置。刷写期间保持供电和有线连接，校验失败不要强刷。

首装前备好所需工具并保存本页。拔掉 WAN 网线，关闭电脑 Wi-Fi，直连 LAN 口，自动获取 IP 和 DNS。仅 TFTP 需要临时设置静态 IP。

## 2. MX4200 / MX4300 安装

### 原厂网页刷入

先[核对机型、校验两个文件并保存设置](#1-下载固件)。全程直连 LAN 口。

1. 登录原厂后台（通常是 `192.168.1.1`，打不开就查有线网卡的默认网关）。
2. 点击页面底部 **CA → Connectivity / 连接**。找不到上传入口时，访问 `https://路由器IP/fwupdate.html`。
3. 再次核对文件名中的机型标识，上传对应的 `squashfs-factory.bin`，点 **Start / 开始**，等待自动重启。

### 用 LuCI 升级另一分区

**LuCI 默认写入另一分区，覆盖该分区的系统。** 不要手动切换分区或再次上传 `factory.bin`。

1. 电脑重新获取 IP 后，登录 `192.168.10.1`（`root`，密码留空）。在 **状态 → 概览** 核对机型和固件版本，不符就停止。
2. 在 **系统 → 备份与更新** 上传同机型的 `squashfs-sysupgrade.bin`。
3. **取消勾选「保留设置并继续使用当前配置」。** 若有写入当前分区的选项，不要勾选。
4. 校验通过再确认，重启后[登录正式系统](#4-登录与日常升级)。

### 双分区救援

**刷写中或无法确认写入已停止时，切勿断电。** 仅限 MX4200 / MX4300，另一分区须有可用固件。用机身底部电源开关切换，无需拔线。

1. 关闭电源。
2. 开机约 3 秒后关机，**连续开关机共 3 次**。
3. 等 5 秒，第 4 次开机后保持通电，等待路由器从另一分区启动。

切换分区不会重刷固件。电脑重新获取 IP 后，按实际启动的系统登录，地址不明时查看有线网卡的默认网关。

## 3. HomeWRK 安装

先[核对机型、校验两个文件并保存设置](#1-下载固件)。下列两种方式都要拆机接 TTL，只选一种启动临时系统。

- **U 盘（推荐）**：保存 U 盘优先启动设置，日后可免拆机救援。准备空 U 盘和 [Rufus 便携版](https://rufus.ie/zh/)。
- **TFTP**：仅本次从网络启动，不改变启动顺序。准备 [Tftpd64](https://github.com/PJO2/tftpd64/releases/)。

### 准备工具

准备 Windows 电脑、网线和 3.3V USB-TTL 转接器，安装驱动并下载 [PuTTY 中文版](https://github.com/larryli/putty/releases/latest)。断网前保存本页，记下发布页的官方稳定版版本号。

### 接线与 PuTTY 设置

1. 路由器断电后拆机。
2. 对照[串口说明](https://openwrt.org/toh/linksys/mx4300#serial)找到白色六针插座的第 1 针（GND）。以下只列前四针，第 1 针在左。无法确认针脚或方向时不要接线。

**只接 GND、TX 和 RX，使用 3.3V TTL。不接 VCC，不用 5V TTL 或 RS-232。**

```text
从左到右：  第1针   第2针   第3针   第4针
路由器：    GND     TX      空      RX
TTL 接线：  GND     RX      不接    TX
```

将 USB-TTL 插入电脑，在「设备管理器 → 端口」查看 COM 号。在 PuTTY 的「会话」中选择串口、填写 COM 号和速度，再到「连接 → 串口」核对其余参数。

```text
连接类型：串口（Serial）
串口：实际 COM 号，例如 COM3
速度：115200
数据位：8
停止位：1
校验：无（None）
流控：无（None）
```

路由器暂不通电。

**以下命令仅在原厂 U-Boot 串口中执行，不使用 SSH。**

**一次复制一个命令框，不带换行。** 在 PuTTY 中右键粘贴，核对整行回显后按回车。确认成功并返回提示符后再继续。

不要一次粘贴多行，串口可能丢字。分号后的命令在前一条报错时仍可能执行，遇到意外报错就停止操作。**丢字时不要按回车**，先清空当前行。长命令可展开逐条版，只输入未执行的命令。

接好串口后，选择[方式一：U 盘（推荐）](#方式一u-盘推荐)或[方式二：TFTP](#方式二tftp)。

### 方式一：U 盘（推荐）

#### 制作启动 U 盘

> [!WARNING]
> 写入会清空整个 U 盘。先备份盘内数据，再核对型号和容量，勿选电脑硬盘。

1. 在 Windows 中显示文件扩展名。将已校验的 `initramfs-uImage.itb` 复制一份，改名为 `initramfs.img`。不要解压或直接复制到 U 盘。
2. 插入 U 盘，以管理员身份打开 Rufus，选中该盘。
3. 按 **Alt＋M** 切换「忽略启动标记」；若状态显示关闭，再按一次，确认已开启。
4. 选 `initramfs.img`，点「开始」。若询问写入方式，选 **DD 镜像模式**。写完后 Windows 提示格式化时点「取消」。

已设置 U 盘优先启动的设备，请返回 [U 盘救援](#u-盘救援)，不再执行以下串口命令。

#### 设置 U 盘优先启动

保存设置后，每次开机都会先尝试从 U 盘启动。未插盘时启动内部系统。只使用可信的启动盘。

打开 PuTTY 串口，将启动 U 盘插入路由器，用原装电源通电。看到 `Hit any key to stop autoboot` 时按键进入 **U-Boot 命令行**（不是 SSH）。

**① 检查原设置**

```text
printenv bootcmd bootusb
```

首次查询须同时看到 `bootcmd=bootipq` 和 `"bootusb" not defined`。已有其他设置或环境校验失败时，停止操作。

**② 设置并复查** 先设置 `bootusb`，再设置 `bootcmd` 并显示两项结果。

```text
setenv bootusb 'usb start && usbboot 44000000 0 && bootm 44000000'
```

```text
setenv bootcmd 'run bootusb; bootipq' ; printenv bootcmd bootusb
```

<details>
<summary>逐条版（与上方二选一）</summary>

```text
setenv bootcmd 'run bootusb; bootipq'
```

```text
printenv bootcmd bootusb
```

</details>

第二次查询应显示以下两行（无需输入）：

- `bootcmd=run bootusb; bootipq`
- `bootusb=usb start && usbboot 44000000 0 && bootm 44000000`

**③ 设置时无报错且两行完全一致才保存。** 保存期间不要断电，保存失败不要重启。

```text
saveenv
```

确认保存成功后，保持 U 盘插入，执行以下命令。重启时不要按键。

```text
reset
```

从串口确认已自动从 U 盘启动临时系统。读取失败或回到原系统时，不要刷写。成功后跳过 TFTP，直接[网页安装正式固件](#网页安装正式固件)。

### 方式二：TFTP

在 Windows 中显示文件扩展名。新建 `C:\tftp`，只把临时镜像复制进去，改名为 `initramfs-uImage.itb`。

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
setenv ipaddr 192.168.1.1 ; setenv serverip 192.168.1.10 ; tftpboot 0x44000000 initramfs-uImage.itb
```

<details>
<summary>逐条版（与上方二选一）</summary>

```text
setenv ipaddr 192.168.1.1
```

```text
setenv serverip 192.168.1.10
```

```text
tftpboot 0x44000000 initramfs-uImage.itb
```

</details>

**② 核对传输结果**

- Tftpd64 请求名：`initramfs-uImage.itb`
- 串口加载地址：`0x44000000`
- `Bytes transferred`：与文件属性中「大小」的字节数一致

**全程无报错、三项都相符且已返回 U-Boot 提示符，才执行下条命令。** [下载失败或一直显示 T？](#遇到问题)

```text
bootm 0x44000000
```

**③ 从串口确认临时系统启动成功。** 启动失败或回到原系统时不要刷写。

关闭 Tftpd64，将有线网卡改回自动获取 IP 和 DNS，直接[网页安装正式固件](#网页安装正式固件)。

### 网页安装正式固件

1. 电脑直连 LAN，自动获取 IP 和 DNS，登录临时系统 `192.168.1.1`（`root`，密码留空）。
2. 在 **状态 → 概览** 核对 `Linksys HomeWRK` 和发布页标注的官方稳定版版本号，并确认页面提示 **系统在恢复（initramfs）模式下运行**。没有提示或信息不符时，**不要刷写**。仅凭机型和版本号无法排除已回到原系统。
3. 若从 U 盘启动，**现在拔出 U 盘**，避免重启后再次进入临时系统。
4. 在 **系统 → 备份与更新**（System → Backup / Flash Firmware）上传 HomeWRK 的 `squashfs-sysupgrade.bin`。
5. **不保留配置。** 若显示保留设置选项，取消勾选。校验失败不要强刷，通过后再确认，等待自动重启，期间不要断电。

临时系统和正式系统地址不同。重启后若页面仍在等待重连，请让电脑重新获取 IP，直接[登录正式系统](#4-登录与日常升级)，不要重复刷写。

### U 盘救援

仅适用于已设置 U 盘优先启动且 U-Boot 正常的 HomeWRK。无需接 TTL。**重刷会清空配置，请尽可能先备份。**

1. [核对机型和文件](#1-下载固件)，记下官方稳定版版本号。用 [Rufus 便携版](https://rufus.ie/zh/) 按说明[制作启动 U 盘](#制作启动-u-盘)。
2. 拔掉 WAN 网线，关闭电脑 Wi-Fi。路由器断电后插入启动 U 盘，再通电。
3. 直接按[网页安装正式固件](#网页安装正式固件)操作。**无法确认进入临时系统时，不要刷写。**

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

首装、U 盘救援重刷或不保留配置升级后，电脑重新获取 IP，用 `root` 登录 `192.168.10.1`，初始密码留空。核对机型和版本，设置管理员密码并修改 Wi-Fi 密码，再接回 WAN。

### 日常升级

仅适用于已运行本项目固件且能登录 LuCI 的设备。

1. 按[机型和硬件版本](#1-下载固件)下载 `squashfs-sysupgrade.bin`，并[校验文件](#校验文件)。
2. 在 **系统 → 备份与更新** 备份配置，再上传固件。
3. 建议取消勾选「保留设置并继续使用当前配置」，尤其是从稳定版迁移到 Snapshot 时。
4. 校验失败不要强刷。校验通过后确认，等待自动重启，期间不要断电。
5. 保留配置时用原地址登录并核对版本。否则按[首次登录](#4-登录与日常升级)操作。查看[默认设置](README.md#默认设置)。

---

[MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2) · [MX4300](https://openwrt.org/toh/linksys/mx4300) · [HomeWRK 上游安装说明](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)
