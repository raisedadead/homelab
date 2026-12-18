# Context is the allowlisted release produced by scripts.display_image, never the checkout.
ARG BASE=scratch
FROM ${BASE}
WORKDIR /opt/display
COPY --chown=10001:10001 app/ ./
USER 10001:10001
ENTRYPOINT ["python", "-EsB", "-m", "scripts.display_gateway"]
