SUMMARY = "Stand-ins for a robot's surroundings when a microduck image runs under QEMU"
DESCRIPTION = "Off unless the QEMU launcher asks on the kernel command line. \
microduck.sim=<host> points robotd, tofd, configd and mediad at a MuJoCo body, \
and names the duck duck-sim on its first such boot."
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = " \
    file://microduck-sim-generator \
    file://microduck-sim-name.service \
    file://mediad.toml \
"

S = "${UNPACKDIR}"

# A duck under QEMU is the only one with a MuJoCo body.
COMPATIBLE_MACHINE = "microduck-qemu"
PACKAGE_ARCH = "${MACHINE_ARCH}"

do_install() {
	install -D -m 0755 ${UNPACKDIR}/microduck-sim-generator \
		${D}${systemd_unitdir}/system-generators/microduck-sim-generator
	install -D -m 0644 ${UNPACKDIR}/microduck-sim-name.service \
		${D}${systemd_system_unitdir}/microduck-sim-name.service
	install -D -m 0644 ${UNPACKDIR}/mediad.toml ${D}${datadir}/microduck-qemu-sim/mediad.toml
}

FILES:${PN} = " \
    ${systemd_unitdir}/system-generators \
    ${systemd_system_unitdir} \
    ${datadir}/microduck-qemu-sim \
"
