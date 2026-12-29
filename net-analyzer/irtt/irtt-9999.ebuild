# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit git-r3 go-module

DESCRIPTION="Isochronous Round-Trip Tester for latency and packet loss measurement"
HOMEPAGE="https://github.com/heistp/irtt"
EGIT_REPO_URI="https://github.com/heistp/irtt.git"
EGIT_BRANCH="master"

LICENSE="GPL-2 BSD"
SLOT="0"
KEYWORDS=""

BDEPEND=">=dev-lang/go-1.25"

src_unpack() {
	git-r3_src_unpack
	go-module_live_vendor
}

src_configure() {
	go-module_src_configure
}

src_compile() {
	ego build -o "${PN}" ./cmd/irtt
}

src_test() {
	ego test ./...
}

src_install() {
	dobin "${PN}"
	dodoc README.md
}
