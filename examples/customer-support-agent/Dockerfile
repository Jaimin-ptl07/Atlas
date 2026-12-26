# syntax=docker/dockerfile:1
# Built by compose.yaml, which also provides the "sdk" directory.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.8.17 /uv /bin/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=sdk pyproject.toml README.md /repo/packages/python-sdk/
COPY --from=sdk src /repo/packages/python-sdk/src
WORKDIR /repo/examples/customer-support-agent
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-editable
COPY support_agent ./support_agent
USER nobody
ENV PATH=/repo/examples/customer-support-agent/.venv/bin:$PATH
ENTRYPOINT ["python", "-m", "support_agent"]
