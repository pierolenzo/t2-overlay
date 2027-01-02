# Copyright 2020-2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

KERNEL_IUSE_GENERIC_UKI=1

inherit kernel-build toolchain-funcs verify-sig

BASE_P=linux-${PV%.*}
PATCH_PV=${PV%_p*}
PATCHSET=linux-gentoo-patches-7.3.11_p1
# https://koji.fedoraproject.org/koji/packageinfo?packageID=8
# forked to git.gentoo.org:fork/fedora/kernel
CONFIG_VER=7.3.5-gentoo
GENTOO_CONFIG_P=gentoo-kernel-config-g19
# GENTOO_KERNEL_VER="7.3.11_p1"
LINUX_T2_PATCHES_VER="7cf48fd020cce4ed73b7fddb347680c4bfb8d6f2"
KAIT2EN_COMMIT="98210056e6251b01064c8bfc6af54cfe307f5783"
SHA256SUM_DATE=20261223
# Debian kconfig commit from:
# https://salsa.debian.org/kernel-team/linux/-/tree/debian/latest/debian/
DEBIAN_COMMIT=d9d0c4f7eab1b424d98882928f7bf655b355234d

DESCRIPTION="Gentoo distribution kernel for Apple T2 Macs with the KaiT2en bridge drivers"
HOMEPAGE="
	https://wiki.gentoo.org/wiki/Project:Distribution_Kernel
	https://www.kernel.org/
	https://t2linux.org/
"
SRC_URI+="
	https://cdn.kernel.org/pub/linux/kernel/v$(ver_cut 1).x/${BASE_P}.tar.xz
	https://cdn.kernel.org/pub/linux/kernel/v$(ver_cut 1).x/patch-${PATCH_PV}.xz
	https://distfiles.gentoo.org/pub/proj/dist-kernel/patchsets/$(ver_cut 1-2)/${PATCHSET}.tar.xz
	https://gitweb.gentoo.org/proj/dist-kernel/gentoo-kernel-config.git/snapshot/${GENTOO_CONFIG_P}.tar.bz2
	https://distfiles.gentoo.org/pub/proj/dist-kernel/config/fedora-kernel-config-${CONFIG_VER}.tar.xz
	https://salsa.debian.org/kernel-team/linux/-/archive/${DEBIAN_COMMIT}/linux-${DEBIAN_COMMIT}.tar.bz2
	https://github.com/pierolenzo/linux-t2-patches/archive/${LINUX_T2_PATCHES_VER}.tar.gz
			-> linux-t2-patches-${LINUX_T2_PATCHES_VER}.tar.gz
	https://github.com/kaiT2en/KaiT2en-Fedora/archive/${KAIT2EN_COMMIT}.tar.gz
		-> kait2en-fedora-${KAIT2EN_COMMIT}.tar.gz
	verify-sig? (
		https://kernel.org/pub/linux/kernel/v$(ver_cut 1).x/sha256sums.asc
			-> linux-$(ver_cut 1).x-sha256sums-${SHA256SUM_DATE}.asc
	)
"
S=${WORKDIR}/${BASE_P}

KEYWORDS="~amd64"
IUSE="debug hardened"

BDEPEND="
	debug? ( dev-util/pahole )
	verify-sig? ( >=sec-keys/openpgp-keys-kernel-20250702 )
"
PDEPEND="
	>=virtual/dist-kernel-${PV}
"

QA_FLAGS_IGNORED="
	usr/src/linux-.*/scripts/gcc-plugins/.*.so
	usr/src/linux-.*/vmlinux
	usr/src/linux-.*/arch/powerpc/kernel/vdso.*/vdso.*.so.dbg
"

VERIFY_SIG_OPENPGP_KEY_PATH=/usr/share/openpgp-keys/kernel.org.asc

src_unpack() {
	if use verify-sig; then
		cd "${DISTDIR}" || die
		verify-sig_verify_signed_checksums \
			"linux-$(ver_cut 1).x-sha256sums-${SHA256SUM_DATE}.asc" \
			sha256 "${BASE_P}.tar.xz patch-${PATCH_PV}.xz"
		cd "${WORKDIR}" || die
	fi

	default
}

apple_t2_prepare_drivers() {
	local upstream=${WORKDIR}/KaiT2en-Fedora-${KAIT2EN_COMMIT}
	local bridge=${upstream}/modules/apple-t2-bridge
	local video=${upstream}/t2-services/t2-ave/kernel
	local dir

	cp "${bridge}/include/linux/apple-t2-bridge.h" include/linux/ || die
	cp -r "${bridge}/drivers/platform/x86/apple" drivers/platform/x86/ || die
	cp "${bridge}"/drivers/usb/host/*.[ch] drivers/usb/host/ || die
	cat "${bridge}/drivers/usb/host/Makefile" >> drivers/usb/host/Makefile || die
	cp "${bridge}/drivers/usb/host/Kconfig" drivers/usb/host/Kconfig.apple-t2 || die
	cp -r "${bridge}/sound/pci/apple-t2" sound/pci/ || die

	for dir in t2-ave t2-sidecar; do
		mkdir "drivers/media/platform/${dir}" || die
		cp "${video}/${dir}"/{*.[ch],Kconfig} "drivers/media/platform/${dir}/" || die
		cp "${FILESDIR}/${dir}.kbuild" "drivers/media/platform/${dir}/Makefile" || die
	done

	eapply "${FILESDIR}/apple-t2-kbuild.patch"
}

src_prepare() {
	local patch
	eapply "${WORKDIR}/patch-${PATCH_PV}"
	eapply "${WORKDIR}/${PATCHSET}"
	eapply "${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}"
	apple_t2_prepare_drivers

	default

	# add Gentoo patchset version
	local extraversion=${PV#${PATCH_PV}}
	sed -i -e "s:^\(EXTRAVERSION =\).*:\1 ${extraversion/_/-}:" Makefile || die

	local merge_configs=()

	# prepare the default config
	case ${ARCH} in
	amd64)
		cp "${WORKDIR}/fedora-kernel-config-${CONFIG_VER}/kernel-x86_64-fedora.config" .config || die
		;;
	*)
		die "Unsupported arch ${ARCH}"
		;;
esac

	local myversion="-t2gentoo-apple-t2-dist"
	use hardened && myversion+="-hardened"
	echo "CONFIG_LOCALVERSION=\"${myversion}\"" > "${T}"/version.config || die
	local dist_conf_path="${WORKDIR}/${GENTOO_CONFIG_P}"

	merge_configs+=(
		"${T}"/version.config
		"${dist_conf_path}"/base.config
		"${dist_conf_path}"/6.12+.config
		"${WORKDIR}/linux-t2-patches-${LINUX_T2_PATCHES_VER}/extra_config"
		"${FILESDIR}/apple-t2.config"
	)
	use debug || merge_configs+=(
		"${dist_conf_path}"/no-debug.config
	)
	if use hardened; then
		merge_configs+=( "${dist_conf_path}"/hardened-base.config )

		tc-is-gcc && merge_configs+=( "${dist_conf_path}"/hardened-gcc-plugins.config )

		if [[ -f "${dist_conf_path}/hardened-${ARCH}.config" ]]; then
			merge_configs+=( "${dist_conf_path}/hardened-${ARCH}.config" )
		fi
	fi

	use secureboot && merge_configs+=(
		"${dist_conf_path}/secureboot.config"
		"${dist_conf_path}/zboot.config"
	)

	kernel-build_merge_configs "${merge_configs[@]}"
}
