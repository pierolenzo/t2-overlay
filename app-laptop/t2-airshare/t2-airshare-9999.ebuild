# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit cargo desktop git-r3 systemd xdg-utils

DESCRIPTION="Quick Share and AirDrop file sharing for Apple T2 MacBooks (live git)"
HOMEPAGE="https://github.com/kaiT2en/KaiT2en-Fedora"
EGIT_REPO_URI="https://github.com/kaiT2en/KaiT2en-Fedora.git"

S="${WORKDIR}/${P}/apps/t2-airshare"

LICENSE="GPL-3+ Apache-2.0 BSD CC0-1.0 ISC MIT MPL-2.0 Unicode-DFS-2016"
SLOT="0"
KEYWORDS=""
IUSE="+gui +systemd"

RDEPEND="
	net-misc/networkmanager
	net-wireless/bluez
	net-wireless/iw
	sys-apps/iproute2
	sys-apps/util-linux
	gui? (
		dev-libs/glib:2
		gui-libs/gtk:4
		gui-libs/libadwaita:1
		x11-libs/cairo
		x11-libs/pango
		x11-libs/gdk-pixbuf:2
	)
	systemd? ( sys-apps/systemd )
"
DEPEND="${RDEPEND}"
BDEPEND="
	gui? ( dev-libs/glib:2 )
	virtual/pkgconfig
"

QA_FLAGS_IGNORED="
	usr/bin/t2airshare
	usr/bin/t2-airshare
	usr/libexec/t2-quickshare-hotspot
"

src_unpack() {
	git-r3_src_unpack
	pushd "${S}" >/dev/null || die
	cargo_live_src_unpack
	popd >/dev/null || die
}

src_prepare() {
	default

	sed -i 's|/usr/local/bin|/usr/bin|g' \
		org.t2airshare.gtk.desktop \
		systemd/t2-airshare.service \
		integration/org.t2airshare.send.desktop \
		integration/t2-airshare-send.servicemenu.desktop \
		integration/t2-airshare-send.nemo_action \
		integration/t2-airshare-send.py || die
	sed -i 's|/usr/local/libexec|/usr/libexec|g' \
		systemd/t2-quickshare-hotspot.service || die
	sed -i 's|/usr/local/share/kait2en|/usr/share/kait2en|g' \
		src/bin/t2-airshare/main.rs || die
}

src_compile() {
	cargo_src_compile $(usex gui "" "--no-default-features")
}

src_test() {
	cargo_src_test $(usex gui "" "--no-default-features")
}

src_install() {
	dobin "$(cargo_target_dir)/t2airshare"
	use gui && dobin "$(cargo_target_dir)/t2-airshare"

	exeinto /usr/libexec
	doexe "$(cargo_target_dir)/t2-quickshare-hotspot"

	insinto /usr/share/dbus-1/system.d
	doins dbus/org.t2airshare.QuickShareHotspot.conf

	insinto /usr/share/dbus-1/system-services
	doins dbus/org.t2airshare.QuickShareHotspot.service

	if use systemd; then
		systemd_dounit systemd/t2-quickshare-hotspot.service
		systemd_douserunit systemd/t2-airshare.service
	fi

	if use gui; then
		domenu org.t2airshare.gtk.desktop
		domenu integration/org.t2airshare.send.desktop
		doicon -s scalable assets/icons/hicolor/scalable/apps/org.t2airshare.gtk.svg

		insinto /usr/share/kio/servicemenus
		newins integration/t2-airshare-send.servicemenu.desktop t2-airshare-send.desktop
		fperms 0755 /usr/share/kio/servicemenus/t2-airshare-send.desktop

		insinto /usr/share/nemo/actions
		doins integration/t2-airshare-send.nemo_action

		insinto /usr/share/nautilus-python/extensions
		doins integration/t2-airshare-send.py
	fi

	dodoc THIRD-PARTY-NOTICES.md
}

pkg_postinst() {
	if use gui; then
		xdg_icon_cache_reload
		xdg_desktop_database_update
	fi

	if use systemd; then
		elog "=========================================================================="
		elog " T2 AirShare (t2-airshare) installed successfully!"
		elog ""
		elog " To enable the user receiver daemon:"
		elog "   $ systemctl --user enable --now t2-airshare.service"
		elog "=========================================================================="
	fi
}

pkg_postrm() {
	if use gui; then
		xdg_icon_cache_reload
		xdg_desktop_database_update
	fi
}
