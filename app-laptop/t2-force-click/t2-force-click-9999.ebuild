# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit cargo desktop git-r3 systemd xdg-utils

DESCRIPTION="Configure trackpad click and force click pressure and actions for Apple T2 MacBooks (live git)"
HOMEPAGE="https://github.com/kaiT2en/KaiT2en-Fedora"
EGIT_REPO_URI="https://github.com/kaiT2en/KaiT2en-Fedora.git"

S="${WORKDIR}/${P}/apps/t2-force-click"

LICENSE="GPL-3+ Apache-2.0 BSD CC0-1.0 ISC MIT MPL-2.0 Unicode-DFS-2016"
SLOT="0"
KEYWORDS=""
IUSE="+modules +systemd"

RDEPEND="
	dev-libs/glib:2
	gui-libs/gtk:4
	gui-libs/libadwaita:1
	x11-libs/cairo
	x11-libs/pango
	x11-libs/gdk-pixbuf:2
	modules? ( sys-kernel/t2-trackpad-modules )
	systemd? ( sys-apps/systemd )
"
DEPEND="${RDEPEND}"
BDEPEND="
	dev-libs/glib:2
	virtual/pkgconfig
"

QA_FLAGS_IGNORED="
	usr/bin/t2-force-click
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
		org.t2forceclick.gtk.desktop \
		systemd/t2-force-click.service || die
	sed -i 's|/usr/local/share/kait2en|/usr/share/kait2en|g' src/main.rs || die
}

src_compile() {
	cargo_src_compile
}

src_test() {
	cargo_src_test
}

src_install() {
	dobin "$(cargo_target_dir)/t2-force-click"

	domenu org.t2forceclick.gtk.desktop
	doicon -s scalable assets/icons/hicolor/scalable/apps/org.t2forceclick.gtk.svg

	if use systemd; then
		systemd_dounit systemd/t2-force-click.service
	fi

	dodoc README.md
}

pkg_postinst() {
	xdg_icon_cache_reload
	xdg_desktop_database_update

	if use systemd; then
		elog "=========================================================================="
		elog " T2 Force Click (t2-force-click) installed successfully!"
		elog ""
		elog " To enable the background daemon (requires t2_precision_trackpad):"
		elog "   # systemctl enable --now t2-force-click.service"
		elog "=========================================================================="
	fi
}

pkg_postrm() {
	xdg_icon_cache_reload
	xdg_desktop_database_update
}
