# The hosted agents, apart from the lake: they reach it over HTTPS like any other client.
ARG PYTHON_IMAGE=python:3.14-slim
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY pyproject.toml README.md ./
COPY ecl_agents/ ecl_agents/
# EXTRAS="[claude]" adds the Claude library. Without it the agents use the lake's own rules, or a model you bring.
ARG EXTRAS=""
# A firm's own package mirror, as for the lake (docs/guides/own-copy.md)
ARG PIP_INDEX_URL
RUN --mount=type=secret,id=pipconf,target=/etc/pip.conf pip install --no-cache-dir ".${EXTRAS}" && useradd --no-create-home --uid 10001 agents
USER agents
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["ecl-agents"]
CMD ["watch"]
