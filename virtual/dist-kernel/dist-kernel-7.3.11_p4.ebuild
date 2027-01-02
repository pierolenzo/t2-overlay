# Copyright 2021-2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

DESCRIPTION="Virtual to depend on any Distribution Kernel"
SLOT="0/${PVR}"
KEYWORDS="~amd64"

RDEPEND="
	|| (
		~sys-kernel/t2gentoo-kernel-7.3.11_p3
		~sys-kernel/t2gentoo-kernel-apple-t2-${PV}
		~sys-kernel/gentoo-kernel-bin-7.3.11_p1
		~sys-kernel/gentoo-kernel-7.3.11_p1
		~sys-kernel/vanilla-kernel-${PV%_p*}
		~sys-kernel/gentoo-kernel-modprep-7.3.11_p1
	)
"
