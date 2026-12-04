#!/bin/bash
# Lab configuration: enable deserialization paths for CVE demonstration
export JAVA_OPTS="$JAVA_OPTS -Djdk.xml.enableTemplatesImplDeserialization=true"
export JAVA_OPTS="$JAVA_OPTS -Dorg.apache.commons.collections.enableUnsafeSerialization=true"
# Required for Java 11+ gadget compatibility
export JAVA_OPTS="$JAVA_OPTS --add-opens=java.base/java.lang=ALL-UNNAMED"
export JAVA_OPTS="$JAVA_OPTS --add-opens=java.base/java.lang.reflect=ALL-UNNAMED"
export JAVA_OPTS="$JAVA_OPTS --add-opens=java.base/java.util=ALL-UNNAMED"
export JAVA_OPTS="$JAVA_OPTS --add-opens=java.base/java.io=ALL-UNNAMED"
