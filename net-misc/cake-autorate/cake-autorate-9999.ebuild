# Copyright 2026 Gentoo Authors
# Distributed under the terms of the GNU General Public License v2

EAPI=8

inherit git-r3 linux-info optfeature systemd

DESCRIPTION="Dynamically adjust CAKE bandwidth based on traffic load and latency"
HOMEPAGE="https://github.com/lynxthecat/cake-autorate"
EGIT_REPO_URI="https://github.com/lynxthecat/cake-autorate.git"
EGIT_BRANCH="master"

LICENSE="GPL-2"
SLOT="0"
KEYWORDS=""
IUSE="+irtt mqtt +tsping"

RDEPEND="
	app-arch/gzip
	>=app-shells/bash-5.0
	>=net-analyzer/fping-5.3
	sys-apps/coreutils
	sys-apps/gawk
	sys-apps/grep
	sys-apps/iproute2
	sys-apps/sed
	irtt? ( >=net-analyzer/irtt-0.9.2 )
	mqtt? ( app-misc/mosquitto )
	tsping? ( net-analyzer/tsping )
"

CONFIG_CHECK="~NET_SCH_CAKE ~IFB"
WARNING_NET_SCH_CAKE="CONFIG_NET_SCH_CAKE is required for the CAKE qdisc managed by cake-autorate."
WARNING_IFB="CONFIG_IFB is recommended for ingress (download) traffic shaping with CAKE."

PATCHES=(
	"${FILESDIR}/0001-gentoo-paths.patch"
)

pkg_setup() {
	linux-info_pkg_setup
}

src_prepare() {
	default

	# Instantiate launcher.sh from upstream template.
	sed \
		-e "s|%%SCRIPT_PREFIX%%|/usr/lib/${PN}|g" \
		-e "s|%%CONFIG_PREFIX%%|/etc/${PN}|g" \
		launcher.sh.template > launcher.sh || die
	if grep -q '%%' launcher.sh; then
		die "Unsubstituted placeholder left in launcher.sh"
	fi
}

src_test() {
	bash tests/log-timestamp.sh check cake-autorate.sh || die
}

src_install() {
	local script_dir="/usr/lib/${PN}"
	local config_dir="/etc/${PN}"

	exeinto "${script_dir}"
	doexe cake-autorate.sh launcher.sh

	insinto "${script_dir}"
	doins defaults.sh lib.sh

	insinto "${config_dir}"
	doins config.primary.sh

	if use mqtt; then
		exeinto "${script_dir}"
		doexe mqtt-publisher.sh

		insinto "${config_dir}"
		doins mqtt-publisher.config.sh
		fperms 0600 "${config_dir}/mqtt-publisher.config.sh"

		systemd_dounit "${FILESDIR}/${PN}-mqtt-publisher.service"
		newinitd "${FILESDIR}/${PN}-mqtt-publisher.initd" "${PN}-mqtt-publisher"
		newconfd "${FILESDIR}/${PN}-mqtt-publisher.confd" "${PN}-mqtt-publisher"
	fi

	dosym "${script_dir}/cake-autorate.sh" "/usr/bin/${PN}"
	dosym "${script_dir}/launcher.sh" "/usr/bin/${PN}-launcher"

	systemd_dounit cake-autorate@.service
	newinitd "${FILESDIR}/${PN}.initd" "${PN}"
	newconfd "${FILESDIR}/${PN}.confd" "${PN}"

	dodoc ANALYSIS.md CHANGELOG.md INSTALLATION.md README.md
	docinto examples
	dodoc fn_parse_autorate_log.m
	docompress -x "/usr/share/doc/${PF}/examples"
}

pkg_postinst() {
	optfeature "fetching remote reflector lists via reflectors_url" net-misc/curl net-misc/wget
	optfeature "using iputils ping instead of fping" net-misc/iputils
	optfeature "syslog integration via logger" sys-apps/util-linux
	optfeature "plotting exported log files with fn_parse_autorate_log.m" sci-mathematics/octave

	elog
	elog "Ensure CAKE qdiscs are already configured on your download/upload interfaces"
	elog "with explicit overhead settings (e.g. via tc or systemd-networkd)."
	elog
	elog "Configure one or more instances in /etc/cake-autorate/config.<interface>.sh"
	elog "using /etc/cake-autorate/config.primary.sh as a template."
	elog
	elog "systemd (replace <interface> with your WAN interface):"
	elog "  systemctl enable --now cake-autorate@<interface>.service"
	elog
	elog "OpenRC (all config.*.sh instances via launcher.sh):"
	elog "  rc-update add cake-autorate default"
	elog "  rc-service cake-autorate start"
	elog "Or symlink /etc/init.d/cake-autorate to /etc/init.d/cake-autorate.<interface>"
	elog "to manage a single instance."
	if use irtt; then
		elog
		elog "pinger_method=irtt is enabled (sys-apps/gawk already ships the 'time' extension)."
	fi

	if use tsping; then
		elog
		elog "pinger_method=tsping is enabled."
	fi

	if use mqtt; then
		elog
		elog "MQTT publisher:"
		elog "  1. Edit /etc/cake-autorate/mqtt-publisher.config.sh (mode 0600)."
		elog "  2. Set log_to_file=1 and output_summary_stats=1 (and/or output_cpu_stats=1)"
		elog "     in /etc/cake-autorate/config.<interface>.sh (under systemd, INVOCATION_ID"
		elog "     defaults log_to_file to 0 unless overridden in the config file)."
		elog "  3. Enable cake-autorate-mqtt-publisher (systemd or OpenRC)."
	fi
}
