# Past our mpph264enc fixes, without which browsers get no video or RGA
# conversions fail (docs/agents/media.md). Replacing SRC_URI is safe only while
# the base recipe has this one git entry; drop the file once meta-rockchip
# reaches f8fe4e36.
SRC_URI:microduck-machine = "git://github.com/JeffyCN/mirrors.git;protocol=https;branch=gstreamer-rockchip"
SRCREV:microduck-machine = "f8fe4e36d9979390c2ee25e8395d1e4556ed3d18"
# `auto` would turn on whenever something brings EGL into the sysroot.
EXTRA_OEMESON:append:microduck-machine = " -Dgpu=disabled"
