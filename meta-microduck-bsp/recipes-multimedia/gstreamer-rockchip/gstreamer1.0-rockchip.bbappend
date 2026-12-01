# Past our two mpph264enc fixes, without which browsers get no video
# (docs/agents/media.md). Replacing SRC_URI is safe only while the base recipe
# has this one git entry; drop the file once meta-rockchip reaches d33af1d.
SRC_URI:microduck-machine = "git://github.com/JeffyCN/mirrors.git;protocol=https;branch=gstreamer-rockchip"
SRCREV:microduck-machine = "d33af1daedf36247782d57d6539bdd1162a1dd07"
# `auto` would turn on whenever something brings EGL into the sysroot.
EXTRA_OEMESON:append:microduck-machine = " -Dgpu=disabled"
