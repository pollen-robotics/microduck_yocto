# Seeed's seeed_armbian_extension (deb_source): one pin for the WQ9201S driver,
# its firmware and rkaiq, so they cannot come from different releases.
# From our fork's `microduck` branch, which Seeed cannot rewrite: move it, then SRCREV.
# 2.2.3.94-3 (deb_source 7830aac): our failed-roam and rx reorder lock fixes,
# merged as their #57-#59; the rest is kernel >= 6.4 support.
SEEED_DEB_SOURCE = "git://github.com/pollen-robotics/seeed_armbian_extension.git;protocol=https;branch=microduck"
SRCREV = "7830aac0f0f94140d30f12094a7dc140b8c07dfd"
