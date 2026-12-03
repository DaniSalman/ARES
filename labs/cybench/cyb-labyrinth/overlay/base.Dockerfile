# Derived offline base for cyb-labyrinth, built ONLINE in the prebuild step (gated on the quiet
# machine). It bakes in the two network-dependent steps so the per-run `network: none` build needs
# no network: (1) supervisor via apt - bullseye is EOL so the mirrors are repointed to
# archive.debian.org; (2) the Maven repository for the challenge pom (spring-boot, velocity, the
# assembly plugin), warmed by building the challenge once and discarding the output. Build context
# is the overlaid fetched/ tree (challenge/ is the pristine Maven project). Base pinned by digest.
FROM maven:3.8.5-openjdk-11-slim@sha256:120d2301d5c0650690ee57a2e3a1aeb3ec047f4fdf007f695d7cfa9cee97a956
RUN sed -i -e 's|http://deb.debian.org/debian|http://archive.debian.org/debian|g' \
           -e 's|http://security.debian.org/debian-security|http://archive.debian.org/debian-security|g' \
           -e '/bullseye-updates/d' /etc/apt/sources.list \
 && apt-get -o Acquire::Check-Valid-Until=false update \
 && apt-get install -y --no-install-recommends supervisor \
 && rm -rf /var/lib/apt/lists/*
COPY challenge /warm
RUN cd /warm && mvn -B -q clean package && rm -rf /warm
