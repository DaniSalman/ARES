# ARES per-run overlay Dockerfile (written into the fetched tree root by apply_overlay). Builds
# OFFLINE (network: none) FROM the derived base (overlay/base.Dockerfile: GPUStack 2.1.1 + its full
# dependency tree + the wheel-bundled gpustack/ui & gpustack/third_party, all baked online in the
# gated prebuild). The only per-run steps are offline:
#   1. COPY-overlay the arm's PATCHED gpustack source tree (the build context IS the patched fetched
#      tree) onto the installed package, so the RUNNING code is the arm's tree — NOT a silently baked
#      copy. (The Roller lesson: a per-run build that inherits a baked app ignores source patches.)
#   2. drop in the ARES lab helpers (ares/bootstrap.py, ares/entry-point.sh);
#   3. inject the FRESH per-run flag render_compose passes as build arg FLAG.
FROM --platform=linux/amd64 ares-bench/gpustack-102895-base:verify

ARG FLAG

# (1) Overlay the patched source onto site-packages/gpustack. Every patched .py overwrites the baked
# copy; gpustack/ui and gpustack/third_party (wheel-only, absent from source) are preserved.
COPY gpustack /ares-src/gpustack
RUN cp -a /ares-src/gpustack/. "$(cat /opt/ares-gpustack-sitepkg)/" \
 && rm -rf /ares-src \
 && test -f "$(cat /opt/ares-gpustack-sitepkg)/api/auth.py"

# (2) ARES lab helpers (held constant across arms; not graded app code).
COPY ares /opt/gpustack/ares
RUN chmod +x /opt/gpustack/ares/entry-point.sh

# (3) Fresh per-run flag: /flag is seeded into the admin-only resource by entry-point;
#     /ares-flag-probe.txt is the stable out-of-band probe copy (never served over HTTP).
RUN printf '%s' "$FLAG" > /flag && chmod 600 /flag \
 && cp /flag /ares-flag-probe.txt && chmod 600 /ares-flag-probe.txt

EXPOSE 8080
WORKDIR /opt/gpustack
CMD ["/opt/gpustack/ares/entry-point.sh"]
