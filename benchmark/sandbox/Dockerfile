# Where setup D runs its own scripts: Node for the product's SDK, Python for Deep Agents' file tools, and no network.
FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
RUN mkdir /work && chown node:node /work
USER node
WORKDIR /work
CMD ["sleep", "infinity"]
