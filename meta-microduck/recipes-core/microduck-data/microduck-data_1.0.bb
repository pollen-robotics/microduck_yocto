SUMMARY = "Persistent data partition at /var/lib/robot"
DESCRIPTION = "Mounts the data partition where the daemon keeps what a user adds, \
and keeps NetworkManager's wifi profiles there too, so both survive a RAUC slot \
switch. Also holds the systemd journal, so logs survive power cuts and \
rollbacks, BlueZ's bonds, so a paired gamepad survives an update, \
timesyncd's clock file, the onboard map, autod's memory and endurance runs."
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = " \
    file://var-lib-robot.mount \
    file://var-lib-bluetooth.mount \
    file://var-lib-systemd-timesync.mount \
    file://var-lib-mapd.mount \
    file://var-lib-autod.mount \
    file://var-lib-endurance.mount \
    file://90-microduck-keyfile.conf \
    file://microduck-data.tmpfiles \
    file://var-volatile-log-journal.mount \
    file://microduck-journal-dir.service \
    file://journal-flush.conf \
    file://microduck-data-grow \
    file://microduck-data-grow.service \
"
S = "${UNPACKDIR}"

inherit systemd features_check
REQUIRED_DISTRO_FEATURES = "systemd"

# The unit name must be the mount point with / -> -.
# microduck-journal-dir.service is not listed: the journal mount pulls it in.
# Nor are the bluetooth, systemd-timesync, mapd and autod mounts: their services'
# StateDirectory= pulls them in.
SYSTEMD_SERVICE:${PN} = "var-lib-robot.mount var-volatile-log-journal.mount var-lib-endurance.mount microduck-data-grow.service"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
	install -d ${D}${systemd_system_unitdir}
	install -m 0644 ${UNPACKDIR}/var-lib-robot.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-lib-bluetooth.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-lib-systemd-timesync.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-lib-mapd.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-lib-autod.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-lib-endurance.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/var-volatile-log-journal.mount ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/microduck-journal-dir.service ${D}${systemd_system_unitdir}/
	install -m 0644 ${UNPACKDIR}/microduck-data-grow.service ${D}${systemd_system_unitdir}/
	install -D -m 0755 ${UNPACKDIR}/microduck-data-grow ${D}${libexecdir}/microduck-data-grow
	install -d ${D}${systemd_system_unitdir}/systemd-journal-flush.service.d
	install -m 0644 ${UNPACKDIR}/journal-flush.conf ${D}${systemd_system_unitdir}/systemd-journal-flush.service.d/microduck.conf

	install -d ${D}${nonarch_libdir}/NetworkManager/conf.d
	install -m 0644 ${UNPACKDIR}/90-microduck-keyfile.conf ${D}${nonarch_libdir}/NetworkManager/conf.d/
	install -d ${D}${nonarch_libdir}/tmpfiles.d
	install -m 0644 ${UNPACKDIR}/microduck-data.tmpfiles ${D}${nonarch_libdir}/tmpfiles.d/microduck-data.conf

	# In the image too, so the wks seeds it into a fresh data partition and
	# utils/seed-wifi.sh finds it before first boot.
	install -d -m 0700 ${D}${localstatedir}/lib/robot/network
	install -d -m 2755 ${D}${localstatedir}/lib/robot/journal
}

FILES:${PN} = " \
    ${systemd_system_unitdir}/var-lib-robot.mount \
    ${systemd_system_unitdir}/var-lib-bluetooth.mount \
    ${systemd_system_unitdir}/var-lib-systemd-timesync.mount \
    ${systemd_system_unitdir}/var-lib-mapd.mount \
    ${systemd_system_unitdir}/var-lib-autod.mount \
    ${systemd_system_unitdir}/var-lib-endurance.mount \
    ${systemd_system_unitdir}/var-volatile-log-journal.mount \
    ${systemd_system_unitdir}/microduck-journal-dir.service \
    ${systemd_system_unitdir}/microduck-data-grow.service \
    ${libexecdir}/microduck-data-grow \
    ${systemd_system_unitdir}/systemd-journal-flush.service.d/microduck.conf \
    ${nonarch_libdir}/NetworkManager/conf.d/90-microduck-keyfile.conf \
    ${nonarch_libdir}/tmpfiles.d/microduck-data.conf \
    ${localstatedir}/lib/robot/network \
    ${localstatedir}/lib/robot/journal \
"

# microduck-daemon ships /var/lib/robot itself; this adds two subdirectories.
# microduck-data-grow: grows the data partition (sfdisk, partx, blockdev) and
# then its ext4, online (resize2fs).
RDEPENDS:${PN} += "microduck-daemon networkmanager \
    util-linux-sfdisk util-linux-partx util-linux-blockdev e2fsprogs-resize2fs"
