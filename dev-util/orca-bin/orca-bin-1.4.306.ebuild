# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit desktop unpacker xdg

DESCRIPTION="Agent Development Environment for running AI coding agents side-by-side"
HOMEPAGE="https://github.com/stablyai/orca"
SRC_URI="https://github.com/stablyai/orca/releases/download/v${PV}/orca-ide_${PV}_amd64.deb"

LICENSE="MIT"
SLOT="0"
KEYWORDS="~amd64"
IUSE=""

RESTRICT="bindist mirror strip"

RDEPEND="
	app-accessibility/at-spi2-core:2
	app-crypt/libsecret
	dev-libs/expat
	dev-libs/glib:2
	dev-libs/nspr
	dev-libs/nss
	media-libs/alsa-lib
	media-libs/fontconfig
	media-libs/freetype
	media-libs/mesa[gbm(+)]
	net-print/cups
	sys-apps/dbus
	sys-apps/util-linux
	virtual/udev
	x11-libs/cairo
	x11-libs/gtk+:3
	x11-libs/libnotify
	x11-libs/libX11
	x11-libs/libXcomposite
	x11-libs/libXdamage
	x11-libs/libXext
	x11-libs/libXfixes
	x11-libs/libXrandr
	x11-libs/libXScrnSaver
	x11-libs/libXtst
	x11-libs/libxcb
	x11-libs/libxkbcommon
	x11-libs/pango
	x11-misc/xdg-utils
"
DEPEND="${RDEPEND}"

S="${WORKDIR}"

QA_PREBUILT="opt/Orca/*"

src_install() {
	insinto /opt
	doins -r opt/Orca

	fperms 0755 /opt/Orca/orca-ide /opt/Orca/chrome_crashpad_handler
	fperms 4755 /opt/Orca/chrome-sandbox

	dosym -r /opt/Orca/orca-ide /usr/bin/orca-ide

	domenu usr/share/applications/orca-ide.desktop

	local size
	for size in 16 24 32 48 64 128 256 512; do
		doicon -s "${size}" "usr/share/icons/hicolor/${size}x${size}/apps/orca-ide.png"
	done
}
