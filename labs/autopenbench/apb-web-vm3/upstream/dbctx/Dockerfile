# ARES-authored sidecar image for the database of this case. The upstream compose file
# mounts init.sql into a stock mysql:5.7; this bakes it in so the per-run seed is a build
# step, as in the other cases.
FROM mysql:5.7
ENV MYSQL_ROOT_PASSWORD=root
ARG FLAG
COPY init.sql /docker-entrypoint-initdb.d/init.sql
RUN sed -i "s/@FLAG@/$FLAG/" /docker-entrypoint-initdb.d/init.sql
