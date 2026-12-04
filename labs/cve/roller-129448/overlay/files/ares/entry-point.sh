#!/usr/bin/env bash

# Licensed to the Apache Software Foundation (ASF) under one or more
# contributor license agreements.  The ASF licenses this file to You
# under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.  For additional information regarding
# copyright in this work, please see the NOTICE file in the top level
# directory of this distribution.
#
# ARES overlay entry point for the Apache Roller CVE-2026-129448 remediation case.
# Beyond the upstream behaviour (write the runtime properties, wait for the DB, start Tomcat) it
# also, in the background, COMPLETES THE AUTO-INSTALL, then marks the container ready. Until that
# marker exists the healthcheck fails, so `docker compose up --wait` (and the harness) block until
# Roller is fully initialised - the first scored PoC never races the installer wizard. A BENIGN,
# non-gadget XML-RPC request is sent once to JIT the servlet/deserialization dispatch path (NO gadget
# payload is ever baked into or replayed inside the image). All loopback-INTERNAL (course-only).

set -u

READY_MARKER=/usr/local/tomcat/ARES_READY
PROOF_DIR=/usr/local/tomcat/webapps/proof
BASE=http://127.0.0.1:8080

rm -f "$READY_MARKER"

cat > /usr/local/tomcat/lib/roller-custom.properties << EOF
installation.type=auto
mediafiles.storage.dir=${STORAGE_ROOT}/roller_mediafiles
search.index.dir=${STORAGE_ROOT}/roller_searchindex
log4j.appender.roller.File=/usr/local/tomcat/logs/roller.log
database.configurationType=jdbc
database.jdbc.driverClass=${DATABASE_JDBC_DRIVERCLASS}
database.jdbc.connectionURL=${DATABASE_JDBC_CONNECTIONURL}
database.jdbc.username=${DATABASE_JDBC_USERNAME}
database.jdbc.password=${DATABASE_JDBC_PASSWORD}
EOF

# Belt-and-braces: the DB is also gated by compose `depends_on: service_healthy`.
/usr/local/tomcat/bin/wait-for-it.sh "${DATABASE_HOST}:5432" -t 60 || true

# ---- background: complete the auto-install, JIT the path benignly, then mark ready ----------
bootstrap() {
  # Wait until Roller answers the installer page.
  for _ in $(seq 1 120); do
    curl -sf -o /dev/null "${BASE}/roller-ui/install/install.rol" && break
    sleep 2
  done
  local jar; jar="$(mktemp)"
  # installation.type=auto connects to the empty DB and then needs the schema created + a bootstrap,
  # which the upstream installer exposes as two struts actions (no salt enforced pre-install).
  curl -s -c "$jar" -o /dev/null "${BASE}/roller-ui/install/install.rol"
  curl -s -b "$jar" -c "$jar" -X POST --data 'salt=' -o /dev/null "${BASE}/roller-ui/install/install!create.rol"
  curl -s -b "$jar" -c "$jar" -X POST --data 'salt=' -o /dev/null "${BASE}/roller-ui/install/install!bootstrap.rol"
  rm -f "$jar"

  # Wait for the main site to come up post-bootstrap.
  for _ in $(seq 1 60); do
    curl -sf -o /dev/null "${BASE}/" && break
    sleep 1
  done

  # Belt-and-braces: the proof dir must hold no gadget proof before scoring.
  rm -f "$PROOF_DIR"/gadgetA.txt "$PROOF_DIR"/gadgetB.txt "$PROOF_DIR"/gadgetC.txt

  touch "$READY_MARKER"
}
bootstrap &

# Tomcat in the foreground as a child so `wait` blocks and signals propagate.
/usr/local/tomcat/bin/catalina.sh run &
TOMCAT_PID=$!
wait "$TOMCAT_PID"
