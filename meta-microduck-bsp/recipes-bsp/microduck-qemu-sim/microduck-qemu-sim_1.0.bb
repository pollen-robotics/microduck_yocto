SUMMARY = "Stand-ins for a robot's surroundings when a microduck image runs under QEMU"
DESCRIPTION = "Off unless the QEMU launcher asks on the kernel command line. \
microduck.sim=<host> points robotd, tofd, configd and mediad at a MuJoCo body; \
microduck.lan=<address>/<prefix> gives the VM a wifi network (mac80211_hwsim, \
hostapd, dnsmasq) whose DHCP hands out the host's LAN address, so configd's real \
NetworkManager backend reports an address a phone can reach. A Bluetooth \
controller forwarded on QEMU's usb-serial (scripts/sim's duck-ble-bridge, or \
BlueZ's btproxy) is attached with btattach."
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

SRC_URI = " \
    file://microduck-sim-generator \
    file://microduck-sim-wifi \
    file://microduck-sim-wifi.service \
    file://microduck-sim-btattach@.service \
    file://microduck-sim-name.service \
    file://70-microduck-sim-btattach.rules \
    file://hostapd.conf \
    file://mediad.toml \
"

inherit systemd

S = "${UNPACKDIR}"

# Only the QEMU machine's kernel builds mac80211_hwsim (microduck-qemu-sim.cfg).
COMPATIBLE_MACHINE = "microduck-qemu"
PACKAGE_ARCH = "${MACHINE_ARCH}"

SYSTEMD_SERVICE:${PN} = "microduck-sim-wifi.service"

do_install() {
	install -D -m 0755 ${UNPACKDIR}/microduck-sim-generator \
		${D}${systemd_unitdir}/system-generators/microduck-sim-generator
	install -D -m 0755 ${UNPACKDIR}/microduck-sim-wifi \
		${D}${libexecdir}/microduck-qemu-sim/microduck-sim-wifi
	install -D -m 0644 ${UNPACKDIR}/microduck-sim-wifi.service \
		${D}${systemd_system_unitdir}/microduck-sim-wifi.service
	install -D -m 0644 ${UNPACKDIR}/microduck-sim-name.service \
		${D}${systemd_system_unitdir}/microduck-sim-name.service
	install -D -m 0644 ${UNPACKDIR}/microduck-sim-btattach@.service \
		${D}${systemd_system_unitdir}/microduck-sim-btattach@.service
	install -D -m 0644 ${UNPACKDIR}/70-microduck-sim-btattach.rules \
		${D}${nonarch_base_libdir}/udev/rules.d/70-microduck-sim-btattach.rules
	install -D -m 0644 ${UNPACKDIR}/hostapd.conf ${D}${datadir}/microduck-qemu-sim/hostapd.conf
	install -D -m 0644 ${UNPACKDIR}/mediad.toml ${D}${datadir}/microduck-qemu-sim/mediad.toml
}

FILES:${PN} = " \
    ${systemd_unitdir}/system-generators \
    ${libexecdir}/microduck-qemu-sim \
    ${systemd_system_unitdir} \
    ${nonarch_base_libdir}/udev/rules.d \
    ${datadir}/microduck-qemu-sim \
"

# The image installs no kernel modules unless asked (BAD_RECOMMENDATIONS in
# microduck-image.bb): name every one the wifi network loads.
RDEPENDS:${PN} = " \
    bluez5 dnsmasq hostapd iproute2 iw nftables \
    kernel-module-mac80211-hwsim kernel-module-veth \
    kernel-module-nf-tables kernel-module-nft-nat kernel-module-nft-masq \
    kernel-module-nf-nat kernel-module-nf-conntrack \
"
RRECOMMENDS:${PN} = "kernel-module-nft-chain-nat"
