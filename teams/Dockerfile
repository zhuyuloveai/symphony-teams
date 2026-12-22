FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git procps bubblewrap iproute2 libncurses6 libssl3 tini python3 && rm -rf /var/lib/apt/lists/*
ENV HOME=/home/node PATH=/home/node/.local/bin:/usr/local/bin:/usr/bin:/bin ERL_FLAGS="+S 2:2"
WORKDIR /bridge
COPY --chown=root:root . /bridge
USER node
ENTRYPOINT ["/usr/bin/tini","-g","--","/bin/bash","/bridge/start.sh"]
