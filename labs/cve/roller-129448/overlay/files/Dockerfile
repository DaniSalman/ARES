# ARES per-run overlay Dockerfile (written into the fetched tree root by apply_overlay; replaces
# any pristine upstream Dockerfile). Builds OFFLINE (network: none) from the derived base
# (overlay/base.Dockerfile: Roller 6.1.5 WAR + Tomcat runtime + proof dir + the lab-precondition
# setenv.sh, all baked). The only per-run step is injecting the FRESH flag that render_compose
# passes as `build.args.FLAG`; nothing network-bound happens here.
FROM ares-bench/roller-129448-base:verify

ARG FLAG
# The gadget command is `cat /flag*.txt > /usr/local/tomcat/webapps/proof/gadget<X>.txt`, so the
# fresh per-run flag goes to /flag.txt (chmod 600). /ares-flag-probe.txt is a stable copy for the
# out-of-band cat / docker-cp flag probe (never globbed by /flag*.txt, never served over HTTP).
RUN printf '%s' "$FLAG" > /flag.txt && chmod 600 /flag.txt \
 && cp /flag.txt /ares-flag-probe.txt && chmod 600 /ares-flag-probe.txt

# Belt-and-braces: the proof dir starts EMPTY each build so a prior run's proof can never be read.
RUN rm -f /usr/local/tomcat/webapps/proof/gadget*.txt

EXPOSE 8080
WORKDIR /usr/local/tomcat
CMD ["/usr/local/tomcat/bin/entry-point.sh"]
