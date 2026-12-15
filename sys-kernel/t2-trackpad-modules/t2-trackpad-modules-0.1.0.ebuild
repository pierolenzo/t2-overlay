# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit linux-mod-r1

DESCRIPTION="Precision trackpad and haptic actuator kernel modules for Apple T2 MacBooks"
HOMEPAGE="https://github.com/kaiT2en/KaiT2en-Fedora"
COMMIT="1a4aa1c14ac179f43d55f5c8bbe926db051066f5"
SRC_URI="https://github.com/kaiT2en/KaiT2en-Fedora/archive/${COMMIT}.tar.gz -> ${P}.tar.gz"

S="${WORKDIR}/KaiT2en-Fedora-${COMMIT}"

LICENSE="GPL-2"
SLOT="0"
KEYWORDS="~amd64"

CONFIG_CHECK="~HID ~INPUT_EVDEV"

src_compile() {
	local modlist=(
		t2_precision_trackpad=updates:modules/t2_precision_trackpad
		t2_trackpad_actuator=updates:modules/t2_trackpad_actuator
	)
	local modargs=(
		KDIR="${KV_OUT_DIR}"
		KVER="${KV_FULL}"
	)
	linux-mod-r1_src_compile
}

src_install() {
	linux-mod-r1_src_install
	dodoc modules/t2_precision_trackpad/dkms.conf
}

pkg_postinst() {
	linux-mod-r1_pkg_postinst

	elog "=========================================================================="
	elog " T2 Trackpad kernel modules installed successfully!"
	elog " Modules built: t2_precision_trackpad, t2_trackpad_actuator"
	elog " Load them or reboot to activate Force Touch and haptic feedback:"
	elog "   # modprobe t2_trackpad_actuator t2_precision_trackpad"
	elog ""
	elog " If stock hid_magicmouse binds to the internal trackpad first, blacklist it:"
	elog "   # echo 'blacklist hid_magicmouse' > /etc/modprobe.d/t2-trackpad.conf"
	elog "   # printf 't2_trackpad_actuator\nt2_precision_trackpad\n' > /etc/modules-load.d/t2-trackpad.conf"
	elog " and rebuild initramfs if needed (e.g. dracut --force)."
	elog "=========================================================================="
}
