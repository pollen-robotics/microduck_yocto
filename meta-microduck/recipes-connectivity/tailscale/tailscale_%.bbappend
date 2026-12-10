FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# Modules only the features removed below import, which Go then never unpacks, so
# do_populate_lic cannot find their LICENSE. A bump that moves one fails there, by name.
LIC_FILES_CHKSUM:remove = " \
    file://pkg/mod/github.com/kr/fs@v0.1.0/LICENSE;md5=591778525c869cdde0ab5a1bf283cd81;spdx=BSD-3-Clause \
    file://pkg/mod/github.com/anmitsu/go-shlex@v0.0.0-20200514113438-38f4b401e2be/LICENSE;md5=45a47c50f5b33ff9ab3347c7db1bfb6a;spdx=MIT \
    file://pkg/mod/github.com/creack/pty@v1.1.24/LICENSE;md5=93958070863d769117fa33b129020050;spdx=MIT \
    file://pkg/mod/k8s.io/client-go@v0.34.0/LICENSE;md5=3b83ef96387f14655fc854ddc3c6bd57;spdx=Apache-2.0 \
    file://pkg/mod/github.com/jmespath/go-jmespath@v0.4.0/LICENSE;md5=9abfa8353fce3f2cb28364e1e9016852;spdx=Apache-2.0 \
    file://pkg/mod/go.yaml.in/yaml/v2@v2.4.4/LICENSE;md5=e3fc50a88d0a364313df4b21ef20c29e;spdx=Apache-2.0 \
    file://pkg/mod/github.com/pkg/sftp@v1.13.6/LICENSE;md5=452fc5cc5a9127a0e828d73423d45035;spdx=BSD-2-Clause \
    file://pkg/mod/github.com/tailscale/gliderssh@v0.3.4-0.20260716005906-1a0f895faf28/LICENSE;md5=ac631f842784b8ec269293a49121236b;spdx=BSD-3-Clause \
    file://pkg/mod/github.com/u-root/u-root@v0.14.0/LICENSE;md5=bf431bf303eaf01f17bef6624d9f2208;spdx=BSD-3-Clause \
    file://pkg/mod/sigs.k8s.io/yaml@v1.6.0/LICENSE;md5=b5d30dd5bc47d1b56b678ac06dead1c7;spdx=BSD-3-Clause \
    file://pkg/mod/github.com/aws/aws-sdk-go-v2/service/ssm@v1.45.0/LICENSE.txt;md5=3b83ef96387f14655fc854ddc3c6bd57;spdx=Apache-2.0 \
"

# A drop-in, not an edited unit, so a bump keeps upstream's other unit changes.
SRC_URI += "file://microduck.conf"

# A robot logs in over its own sshd, never Tailscale SSH (TS-2026-014/015), and has no
# Kubernetes, AWS or BIRD. capture, tap and wakeonlan stay until confirmed unused.
PACKAGECONFIG:remove = "ssh kube aws bird"

do_install:append() {
    install -d ${D}${systemd_system_unitdir}/tailscaled.service.d
    install -m 0644 ${UNPACKDIR}/microduck.conf ${D}${systemd_system_unitdir}/tailscaled.service.d/microduck.conf
}
