#!/bin/bash
set -euo pipefail
export WRT_SSID=MX4200 WRT_WORD=12345678 WRT_IP=192.168.10.1
# Reject unreviewed sources before package or provenance writes.
python3 /cache-scripts/external_packages.py preflight "$DK_OPENWRT"
python3 /cache-scripts/homewrk_dts.py "$DK_OPENWRT"
python3 /cache-scripts/ath11k_backports.py "$DK_OPENWRT"
# Skip only complete upstream backports. Unknown or partial contexts must fail.
for patch_file in /cache-scripts/ath11k-options.patch /cache-scripts/qca-ppe-{shared-lane,mtu}.patch; do
    if ! git -C "$DK_OPENWRT" apply --reverse --check --quiet "$patch_file"; then
        if [[ $patch_file == */qca-ppe-shared-lane.patch ]] &&
           grep -q 'ppe_shared_lane_init' "$DK_OPENWRT/target/linux/qualcommax/files/drivers/net/ethernet/qualcomm/qca_ppe_main.c"; then
            echo 'Unexpected partial shared lane backport' >&2
            exit 1
        fi
        git -C "$DK_OPENWRT" apply "$patch_file"
    fi
done
# Keep regulatory reads and writes on the same extracted caldata file.
python3 - "$DK_OPENWRT" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1]) / 'package/base-files/files/lib/functions/caldata.sh'
text = path.read_text()
old = 'ath11k_remove_regdomain() {\n\tlocal target=$1\n'
new = 'ath11k_remove_regdomain() {\n\tlocal target=${1:-/lib/firmware/$FIRMWARE}\n'
if text.count('ath11k_remove_regdomain() {\n') != 1:
    raise SystemExit('Unsupported ath11k caldata helper boundary')
if text.count(old) == 1:
    path.write_text(text.replace(old, new, 1))
elif text.count(new) != 1:
    raise SystemExit('Unsupported ath11k caldata helper boundary')
PY
# Refresh the ImmortalWrt FullCone patch for firewall4 3722eadc.
# Native context now applies; retain the guarded probe and restricted-zone fallback.
FW4_RECIPE=$DK_OPENWRT/package/network/config/firewall4
FW4_TARGET="$FW4_RECIPE/patches/001-firewall4-add-support-for-fullcone-nat.patch"
FW4_PATCH="$DK_PROFILE/firewall4-fullcone.patch"
if [[ ! -f $FW4_PATCH || ! -s $FW4_PATCH || -L $FW4_PATCH ]]; then
    echo 'ERROR: missing, empty or linked FullCone refresh' >&2
    exit 1
fi
if [[ ! -f $FW4_TARGET || -L $FW4_TARGET ]] ||
   ! grep -Fxq 'PKG_SOURCE_VERSION:=3722eadc088c3ab81389596ca9796112b436583a' "$FW4_RECIPE/Makefile" ||
   ! grep -Fxq 'PKG_MIRROR_HASH:=a95c6cfe419c7d4e22bda5608aa6e46c67dadc9c7096879702d614cc498759d0' "$FW4_RECIPE/Makefile" ||
   [[ $(sha256sum "$FW4_TARGET") != "ce720c5a15bcbf200b8706307c268157a550144d33424acf3680cd092aeb0111  $FW4_TARGET" ]]; then
    echo 'ERROR: unreviewed firewall4 source; check FullCone refresh and upstream absorption' >&2
    exit 1
fi
cp -f "$FW4_PATCH" "$FW4_TARGET"
# End firewall4 patch refresh.

# Apply at package preparation, after native patches.
install_patch() {
    local package="$DK_OPENWRT/$1" patch_file="$DK_PROFILE/$2.patch"
    local target="$package/patches/$3.patch"
    [[ -d $package && -s $patch_file && ! -e $target && ! -L $target ]] || {
        echo "Unexpected $2 patch inputs" >&2
        exit 1
    }
    install -Dm644 "$patch_file" "$target"
}
install_patch package/system/rpcd rpcd-scan 998-scan
install_patch package/network/utils/iwinfo iwinfo-scan 998-scan
install_patch package/network/utils/iwinfo iwinfo-txpower 999-txpower
install_patch feeds/luci/modules/luci-mod-status luci-scan 998-scan
install_patch feeds/luci/modules/luci-mod-network luci-txpower 999-txpower
bash /cache-scripts/packages.sh "$DK_OPENWRT"
python3 /cache-scripts/external_packages.py prepare "$DK_OPENWRT"
bash /cache-scripts/settings.sh
# Replaced package recipes must be reindexed by the final defconfig.
rm -f tmp/info/.*packageinfo* tmp/.packageinfo
