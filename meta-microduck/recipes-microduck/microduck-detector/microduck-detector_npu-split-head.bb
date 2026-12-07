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
# the daemon's DETECTOR_VERSION, a bare tag from v3 on.
#
# Never ahead of the daemon: v3's boxes are fractions of the input, and a daemon
# before 0.23.2 (microduck#631) draws them all in the top-left corner.
DETECTOR_REPO = "pollen-robotics/microduck-duck-detector"
DETECTOR_TAG = "${PV}"

# shortcut: the Hub branch npu-split-head (v3's weights, a split-head 320x192
# .rknn for the NPU branch, microduck#668), not a tag; v4 once it is tagged.
#
# Fetched by commit, recorded as the tag -- a Hub tag can be moved.
DETECTOR_REV = "82529aa00e31b28246dcb0b5241754908065abfc"
DETECTOR_BASE = "https://huggingface.co/${DETECTOR_REPO}/resolve/${DETECTOR_REV}"

# The two files the seeder installs (DETECTOR_FILES), not duck_detect.pt: that is the
# training checkpoint, which nothing on the robot reads. downloadfilename because
# DL_DIR is flat and every retrain uses the same file names.
SRC_URI = "\
    ${DETECTOR_BASE}/duck_detect.rknn;name=rknn;downloadfilename=${BPN}-${PV}-duck_detect.rknn \
    ${DETECTOR_BASE}/duck_detect.onnx;name=onnx;downloadfilename=${BPN}-${PV}-duck_detect.onnx \
"
# The LFS oids at ${DETECTOR_REV}, which are the files' sha256.
SRC_URI[rknn.sha256sum] = "c9b394ba7474216e4f397ba223b79f6c24f8e40224596ae3facdf4ea3d24d64e"
SRC_URI[onnx.sha256sum] = "ffc95dd1c4faa19e3330bf0782c0784e883b9bc81eff97d5b5eefd021ef74933"

# Weights only: one build serves every machine. The Zero 3W, whose NPU is off, uses
# the .onnx; the beta boards the .rknn (with librknnrt).
inherit allarch

S = "${UNPACKDIR}"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

# seed-detector.sh's layout, which scripts/bump-daemon.sh checks. The `seed-` prefix
# and .source are what let `robotctl detector update` move a board past this set.
DETECTOR_ROOT = "/opt/robot/detector/duck"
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
