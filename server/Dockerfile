FROM python:3.13-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
# compose.gpu.yaml sets this to add NVIDIA's libraries, over a gigabyte nobody else needs.
ARG UV_EXTRAS=""
RUN uv sync --frozen --no-dev --no-install-project $UV_EXTRAS
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable $UV_EXTRAS
ENV PATH="/app/.venv/bin:$PATH"

# A new named volume takes the owner of the folder it covers, so these have to exist
# and belong to the server's user before the first start.
RUN useradd --system --uid 10001 --create-home openlimitless \
    && install -d -o openlimitless -g openlimitless /data /models
USER openlimitless

CMD ["openlimitless", "api"]
