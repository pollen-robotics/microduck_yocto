SUMMARY = "The official microduck person detector model"
DESCRIPTION = "The model mediad's person detector runs: person_detect.rknn for the NPU \
and person_detect.onnx, the CPU fallback. Shipped in the image because the read-only OS \
never fetches detectors itself (updaterd skips its Hub refresh on a read-only root). \
Off by default; [follow] runs it when it targets people."
HOMEPAGE = "https://huggingface.co/pollen-robotics/microduck-person-detector"

# What the model repo declares: Ultralytics' COCO yolo11n, cut to its person class
# (duck_detector's scripts/person_onnx.py), whose weights are AGPL-3.0.
LICENSE = "AGPL-3.0-only"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/AGPL-3.0-only;md5=73f1eb20517c55bf9493b7dd6e480788"

# microduck-detector's pattern; PV is the Hub tag. The daemon pins no person version,
# so bump-daemon.sh does not check this one: bump it when the repo gets a new tag.
DETECTOR_REPO = "pollen-robotics/microduck-person-detector"
DETECTOR_TAG = "${PV}"

# Fetched by commit, recorded as the tag -- a Hub tag can be moved.
DETECTOR_REV = "972ea1b4f539ac953719e290fb2b6876e4a49a0c"
DETECTOR_BASE = "https://huggingface.co/${DETECTOR_REPO}/resolve/${DETECTOR_REV}"

# robotd_params::DetectorKind::files, not person_detect.pt (the checkpoint).
SRC_URI = "\
    ${DETECTOR_BASE}/person_detect.rknn;name=rknn;downloadfilename=${BPN}-${PV}-person_detect.rknn \
    ${DETECTOR_BASE}/person_detect.onnx;name=onnx;downloadfilename=${BPN}-${PV}-person_detect.onnx \
"
# The LFS oids at ${DETECTOR_REV}, which are the files' sha256.
SRC_URI[rknn.sha256sum] = "c8f049b2a3ce1e94c9c5d114fe14b52fe7ca68c7cbdf04de3e69b4338f449e5e"
SRC_URI[onnx.sha256sum] = "d283904872a05b7b05c7dc9af8e4bd9f7f6668e29778487b487e19295f3a177b"

inherit allarch

S = "${UNPACKDIR}"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

# The layout updaterd installs (updater::policy::install_set): a seed- set and a
# .source naming the table's repo, so a writable board's refresh moves it on later.
DETECTOR_ROOT = "/opt/robot/detector/person"
DETECTOR_SET = "releases/seed-${DETECTOR_TAG}"

do_install() {
	install -d ${D}${DETECTOR_ROOT}/${DETECTOR_SET}
	for f in ${UNPACKDIR}/${BPN}-${PV}-*; do
		install -m 0644 "$f" ${D}${DETECTOR_ROOT}/${DETECTOR_SET}/"${f##*/${BPN}-${PV}-}"
	done

	cat > ${D}${DETECTOR_ROOT}/${DETECTOR_SET}/.source <<-EOT
		repo=${DETECTOR_REPO}
		version=${DETECTOR_TAG}
	EOT

	ln -snf ${DETECTOR_SET} ${D}${DETECTOR_ROOT}/current
}

FILES:${PN} = "${DETECTOR_ROOT}"
