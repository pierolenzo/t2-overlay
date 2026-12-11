# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

CRATES="
	aes@0.8.4
	aho-corasick@1.1.5
	anstream@1.0.0
	anstyle-parse@1.0.0
	anstyle-query@1.1.5
	anstyle-wincon@3.0.11
	anstyle@1.0.14
	anyhow@1.0.104
	async-broadcast@0.7.2
	async-channel@2.5.0
	async-recursion@1.2.0
	async-trait@0.1.92
	autocfg@1.5.1
	base16ct@0.2.0
	base64@0.22.1
	base64ct@1.8.3
	beef@0.5.2
	bitflags@2.13.2
	block-buffer@0.10.4
	block-padding@0.3.3
	bumpalo@3.20.3
	bytes@1.12.1
	cairo-rs@0.20.12
	cairo-sys-rs@0.20.10
	cbc@0.1.2
	cfg-expr@0.20.10
	cfg-if@1.0.5
	cipher@0.4.4
	clap@4.6.7
	clap_builder@4.6.7
	clap_derive@4.6.7
	clap_lex@1.1.1
	colorchoice@1.0.5
	concurrent-queue@2.5.0
	const-oid@0.9.6
	cpufeatures@0.2.17
	crossbeam-utils@0.8.23
	crypto-bigint@0.5.5
	crypto-common@0.1.7
	der@0.7.10
	digest@0.10.7
	dirs-sys@0.5.0
	dirs@6.0.0
	ecdsa@0.16.9
	either@1.19.0
	elliptic-curve@0.13.8
	endi@1.1.1
	enumflags2@0.7.12
	enumflags2_derive@0.7.12
	env_filter@2.0.0
	env_logger@0.11.11
	equivalent@1.0.3
	errno@0.3.14
	event-listener-strategy@0.5.4
	event-listener@5.4.2
	fastrand@2.5.0
	ff@0.13.1
	field-offset@0.3.6
	fixedbitset@0.5.9
	flume@0.12.0
	fnv@1.0.7
	foldhash@0.1.5
	futures-channel@0.3.34
	futures-core@0.3.34
	futures-executor@0.3.34
	futures-io@0.3.34
	futures-lite@2.6.1
	futures-macro@0.3.34
	futures-sink@0.3.34
	futures-task@0.3.34
	futures-util@0.3.34
	gdk-pixbuf-sys@0.20.10
	gdk-pixbuf@0.20.10
	gdk4-sys@0.9.6
	gdk4@0.9.6
	generic-array@0.14.7
	getrandom@0.2.17
	getrandom@0.4.3
	gio-sys@0.20.10
	gio@0.20.12
	glib-macros@0.20.12
	glib-sys@0.20.10
	glib@0.20.12
	gobject-sys@0.20.10
	graphene-rs@0.20.10
	graphene-sys@0.20.10
	group@0.13.0
	gsk4-sys@0.9.6
	gsk4@0.9.6
	gtk4-macros@0.9.5
	gtk4-sys@0.9.6
	gtk4@0.9.7
	hashbrown@0.15.5
	hashbrown@0.17.1
	heck@0.5.0
	hex@0.4.3
	hkdf@0.12.4
	hmac@0.12.1
	if-addrs@0.15.0
	indexmap@2.14.2
	inout@0.1.4
	is_terminal_polyfill@1.70.2
	itertools@0.14.0
	jiff-core@0.1.4
	jiff-static@0.2.41
	jiff@0.2.41
	js-sys@0.3.107
	lazy_static@1.5.1
	libadwaita-sys@0.7.2
	libadwaita@0.7.2
	libc@0.2.191
	libredox@0.1.25
	linux-raw-sys@0.12.1
	lock_api@0.4.14
	log@0.4.35
	logos-codegen@0.15.1
	logos-codegen@0.16.1
	logos-derive@0.15.1
	logos-derive@0.16.1
	logos@0.15.1
	logos@0.16.1
	mdns-sd@0.21.7
	memchr@2.8.3
	memoffset@0.9.1
	miette-derive@7.6.0
	miette@7.6.0
	mio@1.2.4
	multimap@0.10.1
	once_cell@1.21.4
	once_cell_polyfill@1.70.2
	option-ext@0.2.0
	ordered-stream@0.2.0
	p256@0.13.2
	pango-sys@0.20.10
	pango@0.20.12
	parking@2.2.1
	pem-rfc7468@0.7.0
	petgraph@0.8.3
	pin-project-lite@0.2.17
	pkcs8@0.10.2
	pkg-config@0.3.34
	portable-atomic-util@0.2.8
	portable-atomic@1.15.0
	ppv-lite86@0.2.21
	prettyplease@0.2.37
	primeorder@0.13.6
	proc-macro-crate@3.5.0
	proc-macro2@1.0.107
	prost-build@0.14.4
	prost-derive@0.14.4
	prost-reflect@0.16.5
	prost-types@0.14.4
	prost@0.14.4
	protox-parse@0.9.0
	protox@0.9.1
	quote@1.0.47
	r-efi@6.0.0
	rand@0.8.8
	rand_chacha@0.3.1
	rand_core@0.6.4
	redox_users@0.5.3
	regex-automata@0.4.18
	regex-syntax@0.8.11
	regex@1.13.1
	rfc6979@0.4.0
	rustc_version@0.4.1
	rustix@1.1.6
	rustversion@1.0.23
	scopeguard@1.2.0
	sec1@0.7.3
	semver@1.0.28
	serde@1.0.229
	serde_core@1.0.229
	serde_derive@1.0.229
	serde_repr@0.1.21
	serde_spanned@1.1.3
	sha2@0.10.9
	signal-hook-registry@1.4.8
	signature@2.2.0
	slab@0.4.12
	smallvec@1.16.5
	socket-pktinfo@0.4.1
	socket2@0.6.5
	spin@0.9.9
	spki@0.7.3
	strsim@0.11.1
	subtle@2.6.1
	syn@2.0.119
	syn@3.0.10
	system-deps@7.0.8
	target-lexicon@0.13.5
	tempfile@3.27.0
	thiserror-impl@2.0.21
	thiserror@2.0.21
	tokio-macros@2.7.2
	tokio@1.54.1
	toml@0.9.12+spec-1.1.0
	toml@1.2.1+spec-1.1.0
	toml_datetime@0.7.5+spec-1.1.0
	toml_datetime@1.1.3+spec-1.1.0
	toml_edit@0.25.19+spec-1.1.0
	toml_parser@1.1.5+spec-1.1.0
	toml_writer@1.2.0+spec-1.1.0
	tracing-attributes@0.1.31
	tracing-core@0.1.36
	tracing@0.1.44
	typenum@1.20.1
	uds_windows@1.2.1
	unicode-ident@1.0.27
	unicode-width@0.1.14
	utf8parse@0.2.2
	uuid@1.29.2
	version-compare@0.2.1
	version_check@0.9.5
	wasi@0.11.1+wasi-snapshot-preview1
	wasm-bindgen-macro-support@0.2.130
	wasm-bindgen-macro@0.2.130
	wasm-bindgen-shared@0.2.130
	wasm-bindgen@0.2.130
	windows-link@0.2.1
	windows-sys@0.59.0
	windows-sys@0.61.2
	windows-targets@0.52.6
	windows_aarch64_gnullvm@0.52.6
	windows_aarch64_msvc@0.52.6
	windows_i686_gnu@0.52.6
	windows_i686_gnullvm@0.52.6
	windows_i686_msvc@0.52.6
	windows_x86_64_gnu@0.52.6
	windows_x86_64_gnullvm@0.52.6
	windows_x86_64_msvc@0.52.6
	winnow@0.7.15
	winnow@1.0.5
	zbus@5.19.0
	zbus_macros@5.19.0
	zbus_names@4.3.5
	zcheapstr@1.2.0
	zerocopy-derive@0.8.63
	zerocopy@0.8.63
	zeroize@1.9.1
	zvariant@5.15.1
	zvariant_derive@5.15.1
	zvariant_utils@4.2.0
"

inherit cargo desktop systemd xdg-utils

DESCRIPTION="Quick Share and AirDrop file sharing for Apple T2 MacBooks"
HOMEPAGE="https://github.com/kaiT2en/KaiT2en-Fedora"
COMMIT="1a4aa1c14ac179f43d55f5c8bbe926db051066f5"
SRC_URI="
	https://github.com/kaiT2en/KaiT2en-Fedora/archive/${COMMIT}.tar.gz -> ${P}.tar.gz
	${CARGO_CRATE_URIS}
"

S="${WORKDIR}/KaiT2en-Fedora-${COMMIT}/apps/t2-airshare"

LICENSE="GPL-3+"
# Dependent crate licenses
LICENSE+=" Apache-2.0 BSD CC0-1.0 ISC MIT MPL-2.0 Unicode-DFS-2016"
SLOT="0"
KEYWORDS="~amd64"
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
