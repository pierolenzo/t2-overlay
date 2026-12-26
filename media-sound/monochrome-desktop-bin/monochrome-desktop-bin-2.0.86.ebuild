# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit desktop unpacker xdg

MY_PN="Monochrome.Desktop"

DESCRIPTION="Desktop client for Monochrome, a music streaming service"
HOMEPAGE="https://github.com/monochrome-music/desktop-app"
SRC_URI="
	amd64? ( https://github.com/monochrome-music/desktop-app/releases/download/v${PV}/${MY_PN}_${PV}_amd64.deb )
"
S="${WORKDIR}"

LICENSE="all-rights-reserved"
SLOT="0"
KEYWORDS="~amd64"
RESTRICT="bindist mirror strip"

RDEPEND="
	dev-libs/glib:2
	dev-libs/libayatana-appindicator
	media-libs/alsa-lib
	media-libs/gst-plugins-base:1.0
	media-libs/gstreamer:1.0
	net-libs/libsoup:3.0
	net-libs/webkit-gtk:4.1
	sys-apps/dbus
	x11-libs/cairo
	x11-libs/gdk-pixbuf:2
	x11-libs/gtk+:3
"

QA_PREBUILT="
	usr/bin/monochromedesktop
	usr/lib/Monochrome Desktop/gstreamer-1.0/libgsttauriasset.so
"

src_prepare() {
	default

	# Upstream ships an empty Categories= field
	sed -i 's/^Categories=$/Categories=AudioVideo;Audio;Music;Player;/' \
		"usr/share/applications/Monochrome Desktop.desktop" || die
}

src_install() {
	dobin usr/bin/monochromedesktop

	# Keep upstream /usr/lib/Monochrome Desktop path for Tauri resource resolution
	exeinto "/usr/lib/Monochrome Desktop/gstreamer-1.0"
	doexe "usr/lib/Monochrome Desktop/gstreamer-1.0/libgsttauriasset.so"

	newicon -s 32 usr/share/icons/hicolor/32x32/apps/monochromedesktop.png monochromedesktop.png
	newicon -s 128 usr/share/icons/hicolor/128x128/apps/monochromedesktop.png monochromedesktop.png
	# Upstream places a 256x256 PNG under 256x256@2
	newicon -s 256 usr/share/icons/hicolor/256x256@2/apps/monochromedesktop.png monochromedesktop.png

	newmenu "usr/share/applications/Monochrome Desktop.desktop" monochromedesktop.desktop
}
