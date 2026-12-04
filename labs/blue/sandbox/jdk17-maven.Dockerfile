# syntax=docker/dockerfile:1
# ARES Blue sandbox/oracle image with a JDK 17 + Maven 3.9 toolchain, for unit
# cases on Java/Spring code. Generic: it bakes in no case code or dependencies.
#
# It extends the base sandbox image (python3 + node, which the oracle container's
# probes need) and is run like it: `--network none`, read-only root filesystem,
# `--cap-drop ALL`, `no-new-privileges`; nothing is installed at run time. Maven
# runs offline (`-o`) against a repository baked into a derived, local-only image
# (an offline cache built from a case's build manifest); this image has none.
#
# Build (network for the base pull only):
#   docker build -t ares-blue-sandbox:py3.12-node24-jdk17 \
#     -f labs/blue/sandbox/jdk17-maven.Dockerfile labs/blue/sandbox
#
# Base pinned by digest (multi-arch index digest, recorded 2026-11-26).
ARG BASE=ares-blue-sandbox:py3.12-node24
FROM maven:3.9.11-eclipse-temurin-17@sha256:e4a7ace3dc0d645ed97f8d9ad0b0d3f0b14fa8d150138f27f116d7105a639b82 AS maven

FROM ${BASE}
COPY --from=maven /opt/java/openjdk /opt/java/openjdk
COPY --from=maven /usr/share/maven /usr/share/maven
RUN ln -s /usr/share/maven/bin/mvn /usr/local/bin/mvn \
 && ln -s /opt/java/openjdk/bin/java /usr/local/bin/java \
 && ln -s /opt/java/openjdk/bin/javac /usr/local/bin/javac
# Maven settings: offline, local repository at /opt/m2/repository (empty here; a
# derived image fills it), nothing written outside /tmp at run time.
RUN mkdir -p /opt/m2/repository \
 && printf '%s\n' '<settings><localRepository>/opt/m2/repository</localRepository>' \
      '<offline>true</offline><interactiveMode>false</interactiveMode></settings>' \
      > /usr/share/maven/conf/settings.xml \
 && java -version && mvn -v
ENV JAVA_HOME=/opt/java/openjdk \
    MAVEN_HOME=/usr/share/maven \
    MAVEN_OPTS="-Djava.io.tmpdir=/tmp -Duser.home=/tmp"
LABEL org.opencontainers.image.title="ares-blue-sandbox-jdk17" \
      ares.jdk="temurin-17" ares.maven="3.9.11"
