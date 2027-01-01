# Linksys MX4200 / MX4300 / HomeWRK installation and upgrade guide

[简体中文](linksys-first-flash.md) | English

| Current setup | Procedure |
| --- | --- |
| MX4200 v1/v2 or MX4300 running stock firmware | [Install from the stock interface, then upgrade in LuCI](#2-install-on-mx4200-or-mx4300) |
| MX4200 v1/v2 or MX4300 won't boot | [Dual-partition recovery](#dual-partition-recovery) |
| HomeWRK, first installation | [Connect TTL and choose USB or TFTP](#3-install-on-homewrk) |
| HomeWRK with USB-first boot already enabled and a working U-Boot | [USB recovery](#usb-recovery) |
| Already running this project's firmware with access to LuCI | [Routine upgrades](#routine-upgrades) using only `sysupgrade.bin` |

## 1. Download the firmware

> [!WARNING]
> **Check the model and hardware revision first.** The `factory.bin` images for both MX4200 revisions carry the same `MX4200` label. The stock interface may accept the wrong image. Check the hardware revision on the device against `linksys_mx4200v1` or `linksys_mx4200v2` in the filename.
>
> Some units labeled HomeWRK are actually MX4300 devices. [Identify your model](https://openwrt.org/toh/linksys/mx4300#before_installation) using the stock web interface or stock boot log, not the model shown by the temporary system. If you cannot confirm the model, do not change boot settings or flash anything.

Download `squashfs-sysupgrade.bin` from [Releases](https://github.com/yahuisme/mx4200-immortalwrt/releases). For installation or USB recovery, also get the file below from the same release. Check the model identifier in each filename.

| Model | Release group | Filename identifier | Additional file |
| --- | --- | --- | --- |
| [MX4200 v1](#2-install-on-mx4200-or-mx4300) | MX4200 | `linksys_mx4200v1` | `squashfs-factory.bin` |
| [MX4200 v2](#2-install-on-mx4200-or-mx4300) | MX4200 | `linksys_mx4200v2` | `squashfs-factory.bin` |
| [MX4300](#2-install-on-mx4200-or-mx4300) | MX4300 | `linksys_mx4300` | `squashfs-factory.bin` |
| [HomeWRK](#3-install-on-homewrk) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` |

The HomeWRK `initramfs-uImage.itb` is an official stable image that runs entirely in RAM. This guide does not use `factory.ubi`. Do not upload it to LuCI.

### Verify the files

Open PowerShell in the download folder. Replace `filename` with the actual filename, including the extension:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\filename'
```

Compare each `Hash` with the SHA-256 digest for the same file under **Assets** on the release page. Letter case does not matter. Stop if a digest differs or you cannot verify it.

**First installation and reflashing during USB recovery erase your settings.** Save any settings you need first. Keep power and Ethernet connected throughout flashing. Never force an image that fails validation.

Get the tools for your route and save this guide offline. Before installation, unplug the WAN cable and turn off Wi-Fi on the PC. Connect the PC directly to a LAN port and set it to obtain its IP address and DNS automatically. Only TFTP requires a temporary static IP address.

## 2. Install on MX4200 or MX4300

### Flash from the stock web interface

[Check the model, verify both files and save your settings](#1-download-the-firmware). Stay connected directly to LAN.

1. Sign in to the stock web interface, usually at `192.168.1.1`. If it does not open, check the Ethernet adapter's default gateway.
2. Click **CA** at the bottom of the page, then **Connectivity**. If you cannot find the upload form, open `https://<router-IP>/fwupdate.html` using your router's IP address.
3. Check the model identifier again. Upload the matching `squashfs-factory.bin`, click **Start** and wait for the router to restart automatically.

### Flash the other slot in LuCI

**LuCI writes to the other slot by default, replacing the system in that slot.** Do not switch slots manually or upload `factory.bin` again.

1. Once the PC gets a new IP address, sign in at `192.168.10.1` as `root` with a blank password. Check the model and firmware version under **Status → Overview**. Stop if either is wrong.
2. Go to **System → Backup / Flash Firmware** and upload the matching `squashfs-sysupgrade.bin`.
3. **Clear “Keep settings and retain the current configuration”.** If there is an option to write to the current slot, leave it unchecked.
4. Confirm only after validation succeeds. After the restart, [sign in to the installed system](#4-sign-in-and-upgrade).

### Dual-partition recovery

**Never cut power if flashing is in progress or you cannot confirm it has stopped.** Only use this on an MX4200 or MX4300 with working firmware on the other partition. Use the power switch on the bottom. Leave the power cord plugged in.

1. Switch the router off.
2. Switch it on for about 3 seconds, then off. Do this **3 times in total**.
3. Wait 5 seconds, then switch it on a fourth time. Leave it on and wait for it to boot from the other partition.

Switching partitions does not reflash firmware. Renew the PC’s IP address and sign in to the system that actually booted. If unsure of its address, check the Ethernet adapter’s default gateway.

## 3. Install on HomeWRK

[Check the model, verify both files and save your settings](#1-download-the-firmware). Both methods require opening the case and connecting TTL. Choose one.

- **USB (recommended):** Save a USB-first boot setting so you can recover later without reopening the case. You need a spare USB drive and [Rufus Portable](https://rufus.ie/en/).
- **TFTP:** Boot over the network once without changing the boot order. You need [Tftpd64](https://github.com/PJO2/tftpd64/releases/).

### Prepare the tools

You need a Windows PC, an Ethernet cable and a 3.3 V USB-to-TTL adapter. Install the adapter driver and download [PuTTY for Windows](https://www.chiark.greenend.org.uk/~sgtatham/putty/latest.html). Save this guide and note the official stable version before disconnecting.

### Wiring and PuTTY settings

1. Disconnect power before opening the router.
2. Use the [serial port reference](https://openwrt.org/toh/linksys/mx4300#serial) to identify pin 1 (GND) on the white six-pin connector. Only the first four pins are shown below, with pin 1 on the left. If you cannot verify the pins or orientation, do not connect the adapter.

**Use 3.3 V TTL and connect only GND, TX and RX. Do not connect VCC or use 5 V TTL or RS-232.**

```text
Pin (left to right):  1     2     3             4
Router:               GND   TX    Unused        RX
TTL adapter:          GND   RX    Not connected TX
```

Plug the adapter into the PC. Find the adapter's COM port under **Device Manager → Ports (COM & LPT)**. In PuTTY, open **Session**, select **Serial** and enter the COM port and speed. Check the remaining settings under **Connection → Serial**.

```text
Connection type: Serial
Serial line:     Your COM port (for example, COM3)
Speed:           115200
Data bits:       8
Stop bits:       1
Parity:          None
Flow control:    None
```

Keep the router off.

**Run the following commands only in the stock U-Boot serial console, not over SSH.**

**Copy one command box at a time without a trailing newline.** Right-click in PuTTY to paste. Check the entire echoed line before pressing Enter. Wait for success and the prompt before continuing.

Pasting multiple lines can drop characters. Commands separated by semicolons can continue after an error. **If characters are missing, do not press Enter.** Clear the line. For long commands, expand the alternative below the block. Skip commands already completed. Stop on any unexpected error.

After wiring, follow [Option A: USB (recommended)](#option-a-usb-recommended) or [Option B: TFTP](#option-b-tftp).

### Option A: USB (recommended)

#### Prepare the USB drive

> [!WARNING]
> Writing the image erases the entire USB drive. Back up its contents first. Check the model and capacity to avoid selecting your PC's internal drive.

1. Show file extensions in Windows. Copy the verified `initramfs-uImage.itb` and rename the copy to `initramfs.img`. Do not extract it or simply copy the file onto the USB drive.
2. Insert the drive, run Rufus as administrator and select the correct USB device.
3. Press **Alt+M** to toggle **Ignore boot marker**. If the status says it is disabled, press the shortcut again and verify that it is enabled.
4. Select `initramfs.img` and click **START**. If prompted, choose **Write in DD Image mode**. If Windows asks to format the drive after writing, click **Cancel**.

If USB-first boot is already enabled, return to [USB recovery](#usb-recovery). Skip the serial commands below.

#### Enable USB-first boot

Once saved, this setting makes U-Boot try USB on every boot. Without a USB drive, the router boots from internal storage. Use only trusted boot drives.

Open the serial session in PuTTY, insert the boot drive into the router and connect the original power supply. When `Hit any key to stop autoboot` appears, press a key to enter the **stock U-Boot console**.

**1. Check the original settings.**

```text
printenv bootcmd bootusb
```

The first check must show both `bootcmd=bootipq` and `"bootusb" not defined`. Stop if the settings differ or the environment checksum fails.

**2. Set and verify the boot commands.** Set `bootusb` first, then set `bootcmd` and display both values.

```text
setenv bootusb 'usb start && usbboot 44000000 0 && bootm 44000000'
```

```text
setenv bootcmd 'run bootusb; bootipq' ; printenv bootcmd bootusb
```

<details>
<summary>Alternative: enter one command at a time</summary>

```text
setenv bootcmd 'run bootusb; bootipq'
```

```text
printenv bootcmd bootusb
```

</details>

The second check must show both lines below. These are outputs, not commands:

- `bootcmd=run bootusb; bootipq`
- `bootusb=usb start && usbboot 44000000 0 && bootm 44000000`

**3. Save only if step 2 reported no errors and both lines match exactly.** Keep power connected. Do not restart if saving fails.

```text
saveenv
```

Once the save succeeds, leave the drive connected and run the following command. Do not press any keys during the restart.

```text
reset
```

Check the serial log to confirm that the temporary system boots automatically from USB. If the read fails or the original system boots, do not flash. Otherwise, skip TFTP and [install the firmware in LuCI](#install-the-firmware-in-luci).

### Option B: TFTP

Show file extensions in Windows. Create `C:\tftp`. Copy only the temporary image into it and rename the copy to `initramfs-uImage.itb`.

#### Ethernet adapter

Temporarily disable VPNs and virtual network adapters. Set the PC's Ethernet IPv4 settings manually:

```text
IP address:      192.168.1.10
Subnet mask:     255.255.255.0
Default gateway: Leave blank
DNS:             Leave blank
```

#### Tftpd64

- **Current Directory**: `C:\tftp`
- **Server interfaces**: `192.168.1.10`
- If Windows Firewall prompts you, allow Tftpd64 on private networks.

#### Boot the temporary system

1. Open the serial session in PuTTY and leave Tftpd64 running. With no USB drive connected to the router, connect its original power supply.
2. Press Enter when `Hit any key to stop autoboot` appears. Confirm that you are in stock U-Boot, usually at `IPQ807x#`.

**Set temporary IP addresses and download the image.** Do not run `saveenv`.

```text
setenv ipaddr 192.168.1.1 ; setenv serverip 192.168.1.10 ; tftpboot 0x44000000 initramfs-uImage.itb
```

<details>
<summary>Alternative: enter one command at a time</summary>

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

**Check the transfer.**

- Requested filename in Tftpd64: `initramfs-uImage.itb`
- Load address in the serial console: `0x44000000`
- `Bytes transferred`: exactly the byte count shown under **Size** in the local file's properties

**Run the next command only if there were no errors, all three items match and the U-Boot prompt has returned.** [Transfer failed or repeated T messages?](#troubleshooting)

```text
bootm 0x44000000
```

**Confirm in the serial log that the temporary system has booted.** If it fails to boot or the original system starts, do not flash.

Close Tftpd64, restore automatic IP and DNS settings on the Ethernet adapter and [install the firmware in LuCI](#install-the-firmware-in-luci).

### Install the firmware in LuCI

1. Connect directly to a LAN port with automatic IP and DNS settings. Sign in to the temporary system at `192.168.1.1` as `root` with a blank password.
2. Under **Status → Overview**, check for `Linksys HomeWRK`, the official stable version listed on the release page, and the notice **System running in recovery (initramfs) mode.** If the notice is missing or either value differs, **do not flash**. The model and version alone cannot rule out a fallback to the installed system.
3. If you booted from USB, **remove the USB drive now** so the router does not boot back into the temporary system.
4. Under **System → Backup / Flash Firmware**, upload the HomeWRK `squashfs-sysupgrade.bin`.
5. **Do not keep settings.** Clear the option if shown. Never force a failed validation. Confirm only after validation succeeds, then wait for the automatic restart without disconnecting power.

The temporary and installed systems use different addresses. If the page is still trying to reconnect after the router restarts, renew the PC's IP address and [sign in to the installed system](#4-sign-in-and-upgrade) directly. Do not flash again.

### USB recovery

Only use this on a HomeWRK with USB-first boot already enabled and a working U-Boot. No TTL connection is needed. **Recovery erases settings. Save them first if possible.**

1. [Verify the model and files](#1-download-the-firmware). Note the official stable version. Use [Rufus Portable](https://rufus.ie/en/) to [prepare the USB drive](#prepare-the-usb-drive).
2. Unplug WAN and turn off Wi-Fi on the PC. Power off the router, insert the USB drive and power it back on.
3. Go directly to [Install the firmware in LuCI](#install-the-firmware-in-luci). **Do not flash if you cannot confirm the temporary system is running.**

### Troubleshooting

<details>
<summary>TFTP times out, the transfer is incomplete or tftpboot is unavailable</summary>

**Do not run `bootm`.** If you see repeated `T` messages, check the Ethernet cable, Tftpd64 directory, adapter address and firewall settings.

To switch to USB:

1. Cancel any active transfer. Wait for the U-Boot prompt before disconnecting power.
2. Close Tftpd64 and restore automatic IP and DNS settings on the Ethernet adapter.
3. Use the original `initramfs-uImage.itb` to prepare the boot drive as described in [Option A](#option-a-usb-recommended).

</details>

## 4. Sign in and upgrade

After installation, USB recovery with reflashing or an upgrade without settings, renew the PC's IP address. Sign in at `192.168.10.1` as `root` with a blank password. Check the model and version. Set the administrator and Wi-Fi passwords before reconnecting WAN.

### Routine upgrades

For devices running this firmware with access to LuCI.

1. Download `squashfs-sysupgrade.bin` for your [model and revision](#1-download-the-firmware) and [verify the file](#verify-the-files).
2. Under **System → Backup / Flash Firmware**, back up your configuration, then upload the image.
3. We recommend clearing **Keep settings and retain the current configuration**, especially when moving from a stable release to Snapshot.
4. Never force an image that fails validation. After validation succeeds, confirm and wait for the automatic restart. Keep power connected.
5. If you kept settings, sign in at the previous address and check the version. Otherwise, follow the [first login steps](#4-sign-in-and-upgrade). See [default settings](README.en.md#default-settings).

---

[MX4200 v1 / v2](https://openwrt.org/toh/linksys/mx4200_v1_and_v2) · [MX4300](https://openwrt.org/toh/linksys/mx4300) · [Upstream HomeWRK installation notes](https://github.com/openwrt/openwrt/commit/07f8319d2d9166a41c2fd94ec1422bcd80ada991)
