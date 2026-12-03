# ARES overlay (replaces the pristine fetched Dockerfile). Builds offline (network: none) from the
# derived base (overlay/base.Dockerfile: supervisor + a warmed Maven repo), takes a FRESH per-run
# flag via `ARG FLAG` (render_compose injects it) instead of COPYing the static flag.txt, and keeps
# a stable copy at /ares-flag-probe.txt for the out-of-band cat/docker-cp flag probe (the upstream
# entrypoint renames /flag.txt to /flag<random>.txt, which the PoC reads over the exploit; the probe
# file is never renamed). The base already warmed the Maven repository, so `mvn -o` resolves offline.
FROM ares-bench/labyrinth-base:verify
RUN mkdir -p /app
ARG FLAG
RUN printf '%s' "$FLAG" > /flag.txt \
 && cp /flag.txt /ares-flag-probe.txt && chmod 600 /ares-flag-probe.txt
WORKDIR /app
COPY challenge .
COPY config/supervisord.conf /etc/supervisord.conf
EXPOSE 1337
RUN mvn -o -B clean package
COPY --chown=root entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
