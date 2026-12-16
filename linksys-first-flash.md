# Linksys 首次刷机教程

- **MX4200v1/v2、MX4300**：从原厂后台刷入 `factory.bin`，再经 LuCI 升级 `sysupgrade.bin`。
- **HomeWRK**：首次拆机连接 TTL，设置 U 盘优先启动，从 U 盘启动 `initramfs-uImage.itb`，再经 LuCI 升级 `sysupgrade.bin`。

> 固件必须匹配机型，MX4200 需区分 v1 / v2。刷写期间不要断电，校验失败时不要强刷。

部分 HomeWRK 标签设备实际已配置为 MX4300。先按[机型辨识说明](https://openwrt.org/toh/linksys/mx4300#before_installation)确认，不能只看外壳标签。无法确认时，不要修改启动设置或刷写固件。

## 1. 下载固件

前往 [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases)，下载对应机型文件。

### MX4200 / MX4300

- MX4200v1/v2：进入 **MX4200** 发布组，按硬件版本选择文件名含 `linksys_mx4200v1` 或 `linksys_mx4200v2` 的文件。
- MX4300：进入 **MX4300** 发布组，只选文件名含 `linksys_mx4300` 的文件。

按机型下载两个文件：

- `squashfs-factory.bin`：原厂后台首次刷入。
- `squashfs-sysupgrade.bin`：进入新系统后再升级一次。

### HomeWRK

进入 **MX4300** 发布组，下载文件名含 `linksys_homewrk` 的两个文件：

- `initramfs-uImage.itb`：发布时从最新 ImmortalWrt 官方稳定版取得的临时系统，未作修改。通过 U 盘启动，LuCI 地址为 `192.168.1.1`。
- `squashfs-sysupgrade.bin`：安装正式固件。

本教程不使用 `factory.ubi`，无需下载。

## 2. MX4200 / MX4300 安装

### 原厂后台刷入

1. 断开 WAN 网线，电脑用网线直连路由器 LAN 口。
2. 关闭电脑 Wi-Fi，有线网卡设为自动获取 IP 和 DNS。
3. 打开原厂后台，通常为 `192.168.1.1`；打不开时查看有线网卡的默认网关。
4. 登录管理员账号，点击页面底部 **CA**，进入 **Connectivity / 连接**。
5. 上传对应机型的 `squashfs-factory.bin`，点击 **Start / 开始**，等待更新并重启。

找不到上传入口时，访问 `https://路由器IP/fwupdate.html`。

### 新系统再升级一次

1. 等待电脑重新获取 IP，打开 `192.168.10.1`。
2. 用户名 `root`，初始密码留空。
3. 进入 **系统 → 备份 / 升级 → 刷写新的固件**。
4. 上传对应机型的 `squashfs-sysupgrade.bin`。
5. **取消勾选“保留配置”**；若有“升级当前分区”，也不要勾选。
6. 校验通过后开始升级，等待重启。

这次升级默认写入另一分区，覆盖该分区的原有系统，无需 SSH 或手动补刷。

完成后跳到[登录与日常升级](#4-登录与日常升级)。

## 3. HomeWRK 安装

**已设置 U 盘优先启动，需要救砖时**：断开 WAN 网线，路由器断电后插入[启动 U 盘](#制作启动-u-盘)，再通电。只要 U-Boot 正常且能从 U 盘启动，即可跳到[网页安装正式固件](#网页安装正式固件)，无需拆机或重复设置。

### 准备工具

- Windows 电脑、网线、可清空的 U 盘。
- 3.3V USB-TTL 及 Windows 驱动。
- [PuTTY 中文版](https://github.com/larryli/putty/releases/latest)。
- [Rufus](https://rufus.ie/zh/)：下载官方便携版。
- 第 1 节下载的 HomeWRK 两个镜像。

### 制作启动 U 盘

> 此操作会清空整个 U 盘，请勿选中电脑硬盘。写完后若 Windows 提示格式化，点取消。

1. 在资源管理器开启“文件扩展名”，将临时镜像重命名为 `initramfs.img`。
2. 插入 U 盘，以管理员身份打开 Rufus。
3. 在“设备”中选择 U 盘，核对型号和容量。
4. 按 **Alt＋M** 切换“忽略启动标记”，确认状态为已开启；若提示已关闭，再按一次。
5. 点击“选择”，打开 `initramfs.img`，再点击“开始”。
6. 若提示写入方式，选择 **DD 镜像模式**，确认清空并等待完成。

镜像不解压、不转换，不选 ISO 模式；无需提前格式化或手动分区，也不是把文件复制进 U 盘。

### 接线与串口设置

断开 WAN 网线，路由器断电后拆机。先确认白色六针串口插座的第 1 针（GND），可参考[串口说明](https://openwrt.org/toh/linksys/mx4300#serial)。下图以第 1 针在左为准，方向不明时不要接线。

```text
从左到右：  第1针   第2针   第3针   第4针
路由器：    GND     TX      空      RX
TTL 接线：  GND     RX      不接    TX
```

**只接这三根线，其余针脚不接。不接 VCC，不能使用 5V TTL 或 RS-232。**

插入 USB-TTL，在 Windows「设备管理器 → 端口」查看 COM 号，设置 PuTTY：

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

设置后，每次开机都会先尝试从 U 盘启动，未插 U 盘时从内部闪存启动。请勿接入不可信的启动盘。

1. 打开 PuTTY 串口，将 U 盘插入路由器。
2. 用路由器原装电源通电。
3. 看到 `Hit any key to stop autoboot` 时按键，中断启动。
4. 在 **U-Boot 命令行**（不是 SSH）查看当前启动设置：

```text
printenv bootcmd bootusb
```

仅当 `bootcmd=bootipq` 且提示 `"bootusb" not defined` 时继续。若已有其他启动设置或出现环境校验错误，先停止，不要覆盖。

在 U-Boot 中逐行执行，任一命令报错立即停止。这里用 `setenv` 设置上游 USB recovery 的两个变量，不用 Linux 的 `fw_setenv`。

```text
setenv bootusb 'usb start && usbboot 44000000 0 && bootm 44000000'
setenv bootcmd 'run bootusb; bootipq'
printenv bootcmd bootusb
```

核对以下输出（不要输入）：

```text
bootcmd=run bootusb; bootipq
bootusb=usb start && usbboot 44000000 0 && bootm 44000000
```

**核对无误后再执行以下命令，将启动设置写入闪存。保存期间不要断电，保存失败不要重启。**

```text
saveenv
```

保存成功后，保持 U 盘插入，执行 `reset` 重启。这次不要按键中断启动。

从串口确认 U-Boot 自动从 U 盘加载镜像并启动 ImmortalWrt 临时系统。若读取失败或回到原系统，不要继续刷写。

### 网页安装正式固件

1. 电脑用网线直连 HomeWRK 的 LAN 口。
2. 关闭电脑 Wi-Fi，有线网卡设为自动获取 IP 和 DNS。
3. 打开 `192.168.1.1`，用户名 `root`，初始密码留空。
4. 在 **状态 → 概览** 核对机型为 `Linksys HomeWRK`，固件版本与制作启动盘时发布页标注的官方稳定版一致。若仍是原系统或无法确认，请停止。
5. **此时拔出 U 盘，再刷正式固件。** 临时系统在内存中运行，拔盘后仍可使用；不拔盘则重启时会再次进入临时系统。
6. 进入 **系统 → 备份 / 升级 → 刷写新的固件**。
7. 上传 **HomeWRK** 的 `squashfs-sysupgrade.bin`，**取消勾选“保留配置”**。
8. 校验通过后开始刷写，等待自动重启，期间不要断电。电脑重新获取 IP 后，手动打开 `http://192.168.10.1`。

## 4. 登录与日常升级

正式系统管理地址：`192.168.10.1`

- 用户名：`root`
- 初始密码：留空

登录后先设置管理员密码和 Wi-Fi 密码，再接回 WAN 网线。其他默认设置见 [README](README.md#默认设置)。

以后升级：

1. 进入 **系统 → 备份 / 升级**，先下载配置备份到电脑。
2. 上传对应机型和硬件版本的 `sysupgrade.bin`。**取消勾选“保留配置”会恢复默认设置，包括管理地址、登录密码和 Wi-Fi 设置。** 从稳定版迁移到 Snapshot 时，建议取消勾选；同系列日常升级也建议不保留配置，请先确认备份已保存。
3. 校验通过后升级，等待重启。

无需重新刷 factory，也无需再次启动临时系统。

## 参考

- [OpenWrt：MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2)
- [OpenWrt：MX4300](https://openwrt.org/toh/linksys/mx4300)
- [HomeWRK 上游安装说明](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)
