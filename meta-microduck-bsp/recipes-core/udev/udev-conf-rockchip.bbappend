FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "file://99-microduck-dma-heap.rules"

do_install:append() {
	install -m 0644 ${UNPACKDIR}/99-microduck-dma-heap.rules ${D}${nonarch_base_libdir}/udev/rules.d/
}
