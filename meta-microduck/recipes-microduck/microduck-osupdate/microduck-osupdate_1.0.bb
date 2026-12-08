SUMMARY = "OS updates from a published channel or the hawkBit fleet server"
DESCRIPTION = "Checks os/<machine>/<channel>.env in the public microduck-os bucket, \
downloads and verifies the bundle, installs it with rauc and reboots; reports the \
outcome on the next boot. An HTTP API and page on 127.0.0.1:8090 (every interface \
on the dev image). A timer polls the hawkBit fleet server and installs what it \
assigns, for the next boot. See the script and docs/agents/hawkbit.md."
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = " \
    file://microduck-osupdate \
    file://index.html \
    file://microduck-osupdate.socket \
    file://microduck-osupdate@.service \
    file://microduck-osupdate-report.service \
    file://microduck-osupdate-hawkbit.service \
    file://microduck-osupdate-hawkbit.timer \
"
S = "${UNPACKDIR}"

inherit allarch systemd

# The socket, not the per-connection template it spawns; the timer, not its service.
SYSTEMD_SERVICE:${PN} = "microduck-osupdate.socket microduck-osupdate-report.service microduck-osupdate-hawkbit.timer"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
	install -D -m 0755 ${UNPACKDIR}/microduck-osupdate ${D}${bindir}/microduck-osupdate
	install -D -m 0644 ${UNPACKDIR}/index.html ${D}${datadir}/microduck-osupdate/index.html
	install -d ${D}${systemd_system_unitdir}
	for u in microduck-osupdate.socket microduck-osupdate@.service microduck-osupdate-report.service \
		microduck-osupdate-hawkbit.service microduck-osupdate-hawkbit.timer; do
		install -m 0644 ${UNPACKDIR}/$u ${D}${systemd_system_unitdir}/
	done
}

FILES:${PN} += "${systemd_system_unitdir}/microduck-osupdate@.service ${systemd_system_unitdir}/microduck-osupdate-hawkbit.service"
# rauc to install, curl to fetch (with resume), flock/sha256sum from util-linux and
# coreutils or busybox, systemd-run for the detached apply.
# u-boot-fw-utils: fw_printenv, which apply reads BOOT_<slot>_LEFT with.
# ca-certificates: the bundle is fetched over HTTPS; curl only RRECOMMENDS it.
# microduck-daemon: robotctl, for the battery and the serial hawkBit knows a robot by.
RDEPENDS:${PN} = "rauc curl systemd util-linux-flock u-boot-fw-utils ca-certificates microduck-daemon"
