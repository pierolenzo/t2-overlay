# Copyright 2021-2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

DESCRIPTION="Virtual to depend on any Distribution Kernel"
SLOT="0/${PVR}"
KEYWORDS="~amd64"

RDEPEND="
	|| (
		~sys-kernel/t2gentoo-kernel-${PV}
		~sys-kernel/t2gentoo-kernel-apple-t2-${PV}
		~sys-kernel/gentoo-kernel-bin-${PV}
		~sys-kernel/gentoo-kernel-${PV}
		~sys-kernel/vanilla-kernel-${PV%_p*}
		~sys-kernel/gentoo-kernel-modprep-${PV}
	)
"
