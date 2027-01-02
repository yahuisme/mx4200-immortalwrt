# MX4200 / MX4300 / HomeWRK ImmortalWrt

[简体中文](README.md) | English

Firmware for the Linksys MX4200 v1, MX4200 v2, MX4300 and HomeWRK, built from the [official ImmortalWrt Snapshot source](https://github.com/immortalwrt/immortalwrt/tree/master) (`master` branch).

## Firmware downloads

[Download firmware](https://github.com/yahuisme/mx4200-immortalwrt/releases) · **[First installation](linksys-first-flash.en.md)** · [Routine upgrades](linksys-first-flash.en.md#routine-upgrades) · [HomeWRK USB recovery](linksys-first-flash.en.md#usb-recovery)

Match the model and revision to the identifier in **both** files from one release. For an upgrade, download only `squashfs-sysupgrade.bin`.

| Model | Release group | Filename identifier | First installation, in order |
| --- | --- | --- | --- |
| [MX4200 v1](linksys-first-flash.en.md#2-install-on-mx4200-or-mx4300) | MX4200 | `linksys_mx4200v1` | `factory.bin` → `sysupgrade.bin` |
| [MX4200 v2](linksys-first-flash.en.md#2-install-on-mx4200-or-mx4300) | MX4200 | `linksys_mx4200v2` | `factory.bin` → `sysupgrade.bin` |
| [MX4300](linksys-first-flash.en.md#2-install-on-mx4200-or-mx4300) | MX4300 | `linksys_mx4300` | `factory.bin` → `sysupgrade.bin` |
| [HomeWRK](linksys-first-flash.en.md#3-install-on-homewrk) | MX4300 | `linksys_homewrk` | `initramfs-uImage.itb` → `sysupgrade.bin` |

HomeWRK requires a TTL connection inside the case for first installation. Verify the model in the stock interface or boot log, not from the label alone. **Never upload `factory.ubi` to LuCI.**

## Features

- Upgrades write to the other firmware slot by default on MX4200 v1/v2 and MX4300.
- TCP connections originating on the router use BBR congestion control by default.
- Includes Simplified Chinese language support for LuCI and the Aurora theme.

## Preinstalled apps

| App | Purpose |
| --- | --- |
| [EasyMesh](https://github.com/yahuisme/packages/tree/main/luci-app-easymesh) | Set up controllers and agents and check backhaul status. Disabled by default. |
| [EasyProxy](https://github.com/yahuisme/packages/tree/main/luci-app-easyproxy) | Manage proxy connections. Includes sing-box-tiny; requires configuration. |
| Advanced Reboot | Switch boot slots on MX4200 v1/v2 and MX4300. Native LuCI does not support slot switching on HomeWRK. |
| CPU performance | Adjust the CPU frequency scaling policy. |
| Aurora settings | Customize the theme and interface. |
| Web terminal | Access the command line in a browser. |
| Wake on LAN | Wake devices on your local network. |

Update the Aurora theme, settings app and Chinese language pack through [Aurora's signed APK repository](https://github.com/eamonxg/luci-theme-aurora).

## Default settings

These defaults apply after a first installation or an upgrade without retained settings. Set an administrator password and change the Wi-Fi password immediately after signing in.

- Web interface: [192.168.10.1](http://192.168.10.1/)
- Username: `root`. Leave the password blank on first login.
- Wi-Fi password: `12345678`
- Wi-Fi name: `MX4200` on MX4200 v1/v2; `MX4300` on MX4300 and HomeWRK

Wi-Fi presets apply only if the router detects all three radio bands in the expected configuration on first boot. The default region is `US`. Select the correct region for local regulations. Configured power is not a measurement of actual output.

| Setting | 2.4 GHz | 5 GHz (lower band) | 5 GHz (upper band) |
| --- | --- | --- | --- |
| Radio | Enabled | Disabled | Enabled |
| Encryption | WPA2-PSK (CCMP) | WPA2-PSK (CCMP) | WPA2-PSK (CCMP) |
| Channel | 11 | 48 | 149 |
| Configured power | 25 dBm | 25 dBm | 25 dBm |

## Builds and releases

Builds run daily or manually via [GitHub Actions](https://github.com/yahuisme/mx4200-immortalwrt/actions/workflows/MX4200.yml). Only the latest firmware in each release group is retained. Build records are kept for 30 days.

[ath11k backports (Chinese)](scripts/ath11k-patches/README.md) · [ttyd compatibility patch](https://github.com/immortalwrt/packages/blob/master/utils/ttyd/patches/110-run-libuv-loop-directly.patch) ([upstream proposal](https://github.com/tsl0922/ttyd/pull/1589)) · [ARM64 build environment (Chinese)](docker/README.md)
