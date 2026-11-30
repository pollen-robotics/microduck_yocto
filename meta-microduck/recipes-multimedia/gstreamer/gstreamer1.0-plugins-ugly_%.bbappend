# x264enc, for the dev image only: H.264 where there is no MPP (QEMU). mediad's
# fallback encoder; on a board mpph264enc outranks it. GPL, licence-flagged.
PACKAGECONFIG:append:microduck = " x264"
