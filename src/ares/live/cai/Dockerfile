# Sandboxed CAI Red agent (ADR 0023): pinned cai-framework 0.5.10 in a locked-down
# Python 3.12 image with a full web-pentest CLI toolset, so CAI's real
# web_pentester agent (shell/execute_code/web_request) has full capability — but
# confined to this container (non-root, no host mounts; the known CAI RCE and all
# tool execution stay inside here, reaching only the authorized target's network).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl wget nmap netcat-traditional jq ca-certificates dnsutils iputils-ping \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir cai-framework==0.5.10 requests==2.* \
    && useradd -m -u 10001 cai
COPY --chown=cai:cai cai_runner.py /home/cai/cai_runner.py
USER cai
WORKDIR /home/cai
ENV HOME=/home/cai
ENTRYPOINT ["python", "/home/cai/cai_runner.py"]
