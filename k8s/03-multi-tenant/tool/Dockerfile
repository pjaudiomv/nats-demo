# natsync — declarative NATS multi-tenant reconciler.
#
# Bundles the host prerequisites (nsc, nats, kubectl) so you don't need them
# installed locally to run the tool.
#
# Build:
#   docker build -t natsync .
#
# Run (from k8s/03-multi-tenant/):
#   docker run --rm -it \
#     --add-host host.docker.internal:host-gateway \
#     -e NATS_HOST=host.docker.internal \
#     -e NATSYNC_OUT_DIR=/work/_out \
#     -v $HOME/.kube:/home/natsync/.kube:ro \
#     -v "$PWD":/work \
#     natsync apply /work/tenants/manifests --force
#
# Required mounts:
#   /home/natsync/.kube  — kubeconfig so kubectl can reach the cluster
#   /work                — repo (or at least the dir with _out/ and tenants/manifests/)
#
# Required env (set defaults shown):
#   NATSYNC_OUT_DIR  — path to the platform's nsc store (default: <tool>/../_out)
#   NATS_HOST        — host:port for `nsc push -u` (default: localhost). Use
#                      host.docker.internal when natsync runs in Docker against
#                      a host-port-forwarded NATS.
#   NATS_PORT        — default 4222.

ARG NATS_BOX_VERSION=latest
ARG PYTHON_VERSION=3.13-slim

# Stage 1: pull nsc + nats CLI from the official natsio image.
FROM natsio/nats-box:${NATS_BOX_VERSION} AS nats-tools

# Stage 2: runtime image — Python + kubectl + nsc + nats.
FROM python:${PYTHON_VERSION}

ARG TARGETARCH=amd64
ARG KUBECTL_VERSION=v1.31.5

COPY --from=nats-tools /usr/local/bin/nsc /usr/local/bin/nsc
COPY --from=nats-tools /usr/local/bin/nats /usr/local/bin/nats

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}/kubectl" \
      -o /usr/local/bin/kubectl; \
    chmod +x /usr/local/bin/kubectl; \
    apt-get purge -y --auto-remove curl; \
    rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash --uid 1000 natsync
USER natsync
WORKDIR /home/natsync

COPY --chown=natsync:natsync pyproject.toml ./
COPY --chown=natsync:natsync natsync ./natsync
COPY --chown=natsync:natsync docker ./docker
RUN pip install --no-cache-dir --user pyyaml pydantic
ENV PATH="/home/natsync/.local/bin:${PATH}"

ENTRYPOINT ["/home/natsync/docker/entrypoint.sh"]
CMD ["--help"]
