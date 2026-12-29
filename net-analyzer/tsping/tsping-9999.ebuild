# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit fcaps git-r3 meson

DESCRIPTION="Round-robin ICMP echo and timestamp ping utility"
HOMEPAGE="https://github.com/Lochnair/tsping"
EGIT_REPO_URI="https://github.com/Lochnair/tsping.git"
EGIT_BRANCH="main"

LICENSE="BSD"
SLOT="0"
KEYWORDS=""

DEPEND="elibc_musl? ( sys-libs/argp-standalone )"
RDEPEND="${DEPEND}"

FILECAPS=( cap_net_raw+ep usr/bin/tsping )

src_install() {
	dobin "${BUILD_DIR}/${PN}"
	dodoc README.md
}
