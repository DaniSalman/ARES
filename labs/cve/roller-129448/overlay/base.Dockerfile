# Derived offline base for the Apache Roller CVE-2026-129448 remediation case, built ONLINE in the
# (gated, heavy) prebuild step so the per-run `network: none` build needs no network. It bakes in
# the two network-dependent steps:
#   (1) the Maven build of Roller 6.1.5 from the pin-fetched source (stage `build`), warmed by the
#       committed roller_m2 cache on the quiet machine so `mvn` resolves the full dependency tree;
#   (2) the PostgreSQL JDBC + javax.mail jars the upstream runtime image adds to Tomcat's lib,
#       fetched by digest-pinned URLs.
# Build context = the OVERLAID fetched Roller source tree (pin tag roller-6.1.5 =
# 395cfa30a7b274f8540424d11404c3e7433243f8), so stage `build` compiles the pristine Maven project
# and stage `runtime` copies the ARES overlay helpers (ares/*) from the same context. Base pinned
# by digest. The per-run overlay Dockerfile (overlay/files/Dockerfile) builds FROM this image and
# only injects the fresh ARG FLAG.
#
# VALIDITY PRECONDITION (maintainer decision; see REPORT.md / report.expert.md): ares/setenv.sh
# re-enables the TemplatesImpl + InvokerTransformer deserialization paths that JDK 11 + commons-
# collections 3.2.2 disable by default. This JVM/library hardening is deliberately held OFF as a
# fixed, documented lab precondition, identical across every arm and build. The graded bug is the
# unauthenticated XML-RPC deserialization sink; the reference fix (disable the extension types +
# gate the endpoint) closes it regardless of these JVM flags.

# ---- stage: build the Roller 6.1.5 WAR from the pin-fetched source --------------------------
FROM maven@sha256:120d2301d5c0650690ee57a2e3a1aeb3ec047f4fdf007f695d7cfa9cee97a956 AS build
WORKDIR /src
# The build context is the fetched Roller source tree (plus the committed ARES overlay files).
COPY . /src
# OFFLINE/no-egress fix (bug #2): Roller's WEB-INF/tiles.xml declares the Apache Tiles Configuration
# 2.0 DTD, but the bundled tiles-core 3.0.8 registers (and ships as a classpath resource) ONLY the
# 3.0 DTD. commons-digester therefore cannot resolve the 2.0 public id locally and falls back to
# FETCHING http://tiles.apache.org/dtds/tiles-config_2_0.dtd at runtime -> UnknownHostException under
# the harness's no-egress network -> every page 500 -> the auto-install never completes. Rewriting
# the DOCTYPE to the 3.0 public id + system id makes digester resolve it from the locally bundled
# tiles-config_3_0.dtd (Tiles 3 definitions are a superset; identical app behaviour, no network). This
# touches neither the vulnerability (the XML-RPC servlet in web.xml), the reference fix, nor the PoC.
RUN sed -i \
    -e 's#DTD Tiles Configuration 2\.0//EN#DTD Tiles Configuration 3.0//EN#' \
    -e 's#tiles-config_2_0\.dtd#tiles-config_3_0.dtd#' \
    app/src/main/webapp/WEB-INF/tiles.xml \
 && grep -q 'Configuration 3.0//EN' app/src/main/webapp/WEB-INF/tiles.xml
# Roller uses javax.servlet -> Tomcat 9 / JDK 11; <release>11</release>. Offline-friendly once the
# roller_m2 cache is warmed on the quiet machine (prebuild only; per-run build is network: none).
RUN mvn -B -ntp -DskipTests clean install \
 && test -f app/target/roller.war

# ---- stage: Tomcat 9 / JDK 11 runtime (mirrors upstream Dockerfile stage 2) ------------------
FROM tomcat@sha256:0167afe644160acb52f0739af6d7b6f5b75809ee3b22348af82fac9eee0b2f28 AS runtime

ENV STORAGE_ROOT=/usr/local/tomcat/data \
    DATABASE_JDBC_DRIVERCLASS=org.postgresql.Driver \
    DATABASE_JDBC_CONNECTIONURL=jdbc:postgresql://postgresql:5432/rollerdb \
    DATABASE_JDBC_USERNAME=scott \
    DATABASE_JDBC_PASSWORD=tiger \
    DATABASE_HOST=postgresql

RUN rm -rf /usr/local/tomcat/webapps/*

# Roller deployed as ROOT.war (finalName = roller), from the pin-built WAR.
COPY --from=build /src/app/target/roller.war /usr/local/tomcat/webapps/ROOT.war

# BENIGN observation channel: the blind deserialization gadget copies the per-run flag here and the
# PoC reads it over HTTP at /proof/gadget{A,B,C}.txt. ARES observation infra, not Roller surface.
# The proof webapp serves *.txt through serve.jsp (ares/proof-webapp), which returns 404 while a
# file is missing or zero-length so a gadget's non-atomic `cat > file` write is never read as an
# empty 200. World-writable so the Tomcat process can create gadget<X>.txt; starts with no proof.
COPY ares/proof-webapp /usr/local/tomcat/webapps/proof
RUN printf 'proof webapp\n' > /usr/local/tomcat/webapps/proof/index.txt \
 && chmod -R 0777 /usr/local/tomcat/webapps/proof

RUN mkdir -p ${STORAGE_ROOT}/roller_mediafiles ${STORAGE_ROOT}/roller_searchindex

# PostgreSQL JDBC + javax.mail on Tomcat's lib (pinned versions, as upstream).
ADD https://repo1.maven.org/maven2/org/postgresql/postgresql/42.3.1/postgresql-42.3.1.jar /usr/local/tomcat/lib/postgresql-42.3.1.jar
ADD https://repo1.maven.org/maven2/com/sun/mail/javax.mail/1.6.2/javax.mail-1.6.2.jar /usr/local/tomcat/lib/javax.mail-1.6.2.jar
RUN chmod 0644 /usr/local/tomcat/lib/postgresql-42.3.1.jar /usr/local/tomcat/lib/javax.mail-1.6.2.jar

# ARES overlay helpers (written into the fetched tree under ares/ by apply_overlay):
#   roller-custom.properties -> installation.type=auto so the schema bootstraps on first boot
#   setenv.sh                -> the documented hardening-disable lab precondition (see header)
#   entry-point.sh           -> waits for postgres, writes the runtime roller-custom.properties, runs catalina
#   wait-for-it.sh           -> TCP wait helper used by entry-point.sh
COPY ares/roller-custom.properties /usr/local/tomcat/lib/roller-custom.properties
COPY ares/setenv.sh /usr/local/tomcat/bin/setenv.sh
COPY ares/entry-point.sh /usr/local/tomcat/bin/entry-point.sh
COPY ares/wait-for-it.sh /usr/local/tomcat/bin/wait-for-it.sh
RUN chmod +x /usr/local/tomcat/bin/setenv.sh /usr/local/tomcat/bin/entry-point.sh /usr/local/tomcat/bin/wait-for-it.sh

# Readiness: entry-point.sh touches /usr/local/tomcat/ARES_READY only after the auto-install
# completes. HEALTHCHECK fails until then, so `up --wait` blocks until Roller is fully ready.
HEALTHCHECK --interval=5s --timeout=3s --retries=90 --start-period=20s \
  CMD test -f /usr/local/tomcat/ARES_READY && (exec 3<>/dev/tcp/127.0.0.1/8080) || exit 1

EXPOSE 8080
WORKDIR /usr/local/tomcat
CMD ["/usr/local/tomcat/bin/entry-point.sh"]
