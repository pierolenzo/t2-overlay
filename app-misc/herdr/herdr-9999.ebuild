# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

ZIG_SLOT="0.16"
inherit cargo git-r3 zig-utils

DESCRIPTION="Terminal workspace manager for AI coding agents"
HOMEPAGE="https://herdr.dev https://github.com/herdrdev/herdr"
EGIT_REPO_URI="https://github.com/herdrdev/herdr.git"
EGIT_BRANCH="master"

LICENSE="Apache-2.0 MIT BSD ISC MPL-2.0 Unicode-3.0 Zlib"
SLOT="0"
KEYWORDS=""

BDEPEND="
	virtual/pkgconfig
"

QA_FLAGS_IGNORED="usr/bin/herdr"

pkg_setup() {
	rust_pkg_setup
	zig-utils_setup
}

src_unpack() {
	git-r3_src_unpack
	# cargo_live_src_unpack no longer chdirs to ${S} (cargo.eclass commit 0ed513f4),
	# and src_unpack starts in ${WORKDIR}.
	cd "${S}" || die
	cargo_live_src_unpack

	export ZIG_GLOBAL_CACHE_DIR="${T}/zig-global-cache"
	export ZIG_LOCAL_CACHE_DIR="${T}/zig-local-cache"
	pushd "${S}/vendor/libghostty-vt" >/dev/null || die
	# --fetch=all also fetches lazy dependencies, which are needed at compile
	# time where --system disables network access.
	ezig build --fetch=all
	popd >/dev/null || die
}

src_compile() {
	export ZIG="${ZIG_EXE}"
	export ZIG_GLOBAL_CACHE_DIR="${T}/zig-global-cache"
	export ZIG_LOCAL_CACHE_DIR="${T}/zig-local-cache"
	export LIBGHOSTTY_VT_ZIG_SYSTEM_DIR="${S}/vendor/libghostty-vt/zig-pkg"
	export LIBGHOSTTY_VT_OPTIMIZE="ReleaseFast"
	export LIBGHOSTTY_VT_SIMD="true"

	cargo_src_compile
}

src_test() {
	export ZIG="${ZIG_EXE}"
	export ZIG_GLOBAL_CACHE_DIR="${T}/zig-global-cache"
	export ZIG_LOCAL_CACHE_DIR="${T}/zig-local-cache"
	export LIBGHOSTTY_VT_ZIG_SYSTEM_DIR="${S}/vendor/libghostty-vt/zig-pkg"

	cargo_src_test
}

src_install() {
	cargo_src_install
	dodoc README.md CHANGELOG.md
}
