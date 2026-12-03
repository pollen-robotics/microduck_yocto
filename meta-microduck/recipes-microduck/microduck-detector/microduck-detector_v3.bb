SUMMARY = "The official microduck duck detector model"
DESCRIPTION = "The model mediad's duck detector runs: duck_detect.rknn for the NPU and \
duck_detect.onnx, the CPU fallback. Shipped in the image so a robot can look for ducks \
without ever having been online. The detector itself stays off by default \
([duck_detector] enabled in robotd.toml)."
HOMEPAGE = "https://huggingface.co/pollen-robotics/microduck-duck-detector"

# What the model repo declares. It is fine-tuned from Ultralytics' yolo11n.pt (the
# model card says so), whose weights Ultralytics publishes under AGPL-3.0.
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"

# The policy set's pattern (docs/agents/daemon-recipe.md, "Policy set"); PV is
# the daemon's DETECTOR_VERSION. Tags are bare versions from v3 on (duck-v1 was the
# last prefixed one), which is also what `robotctl duck-detector update` offers.
#
# v3 is the first model whose boxes are fractions of the input rather than pixels
# (microduck#631): a daemon older than that draws every box in the top-left corner,
# so this pin moves with the daemon bump, never ahead of it.
DETECTOR_REPO = "pollen-robotics/microduck-duck-detector"
DETECTOR_TAG = "${PV}"

# Fetched by commit, recorded as the tag -- a Hub tag can be moved.
DETECTOR_REV = "9b24ae0589c97b43611dfd97247a2fcbec9c8bae"
DETECTOR_BASE = "https://huggingface.co/${DETECTOR_REPO}/resolve/${DETECTOR_REV}"

# The two files the seeder installs (DETECTOR_FILES), not duck_detect.pt: that is the
# training checkpoint, which nothing on the robot reads. downloadfilename because
# DL_DIR is flat and every retrain uses the same file names.
SRC_URI = "\
    ${DETECTOR_BASE}/duck_detect.rknn;name=rknn;downloadfilename=${BPN}-${PV}-duck_detect.rknn \
    ${DETECTOR_BASE}/duck_detect.onnx;name=onnx;downloadfilename=${BPN}-${PV}-duck_detect.onnx \
"
# The LFS oids at ${DETECTOR_REV}, which are the files' sha256.
SRC_URI[rknn.sha256sum] = "e8eb813a5c2dd8e9e1ca918190f5741b09a52b3ae7ac89cc3f1f07b97662eef4"
SRC_URI[onnx.sha256sum] = "ffc95dd1c4faa19e3330bf0782c0784e883b9bc81eff97d5b5eefd021ef74933"

# Weights only: one build serves every machine. The Zero 3W, whose NPU is off, uses
# the .onnx; the beta boards the .rknn (with librknnrt).
inherit allarch

S = "${UNPACKDIR}"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

# The seeder's layout: releases/seed-<tag> beside a relative `current` symlink. The
# `seed-` prefix and the .source record are what let `robotctl duck-detector update`
# move a board past this set later, and what seed-detector.sh reads to leave it alone.
DETECTOR_ROOT = "/opt/robot/detector"
DETECTOR_SET = "releases/seed-${DETECTOR_TAG}"

do_install() {
	install -d ${D}${DETECTOR_ROOT}/${DETECTOR_SET}
	for f in ${UNPACKDIR}/${BPN}-${PV}-*; do
		install -m 0644 "$f" ${D}${DETECTOR_ROOT}/${DETECTOR_SET}/"${f##*/${BPN}-${PV}-}"
	done

	# The seeder also writes fetched=, a build date here, which would only cost
	# reproducibility; updater::policy::Source ignores keys it does not know.
	cat > ${D}${DETECTOR_ROOT}/${DETECTOR_SET}/.source <<-EOT
		repo=${DETECTOR_REPO}
		version=${DETECTOR_TAG}
	EOT

	ln -snf ${DETECTOR_SET} ${D}${DETECTOR_ROOT}/current
}

FILES:${PN} = "${DETECTOR_ROOT}"
