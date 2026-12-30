# The web app is the same files on every kind of computer, so it is built once, on the one that builds.
# `web` and `design` are the folders of those names, which compose.build.yaml passes beside this one.
FROM --platform=$BUILDPLATFORM node:24-trixie-slim AS web-build
RUN corepack enable
WORKDIR /build/web
COPY --from=web package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY --from=design . /build/design
COPY --from=web . .
RUN pnpm build

# What runs dots.scribe-mini. No package can yet, so it is built from its source.
FROM python:3.13-slim-trixie AS speech-runner
RUN apt-get update && apt-get install --yes --no-install-recommends cmake g++ git make
COPY scripts/speech-runner /
RUN /speech-runner /built

FROM python:3.13-slim-trixie

# pg_dump has to be at least as new as the Postgres in compose.yaml, and Debian's is older.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install --yes --no-install-recommends postgresql-client-18 \
    # What finds a graphics card for Cohere Transcribe, and what NVIDIA's part of it opens. Without
    # libEGL.so.1 that part finds no card. Its package brings Mesa, 208 MB that nothing here uses, so
    # only its files are taken.
    && apt-get install --yes --no-install-recommends libvulkan1 libxext6 libglvnd0 \
    && apt-get download libegl1 && dpkg-deb --extract libegl1_*.deb / && rm libegl1_*.deb \
    && rm -rf /var/lib/apt/lists/*

COPY --from=speech-runner /built/libspeech.so /usr/local/lib/wordfob/
ENV WORDFOB_SPEECH_LIBRARY=/usr/local/lib/wordfob/libspeech.so
RUN python -c 'import ctypes, os; ctypes.CDLL(os.environ["WORDFOB_SPEECH_LIBRARY"])'

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
# compose.gpu.yaml sets this to add NVIDIA's libraries, over a gigabyte nobody else needs.
ARG UV_EXTRAS=""
RUN uv sync --frozen --no-dev --no-install-project $UV_EXTRAS
# The model that search by meaning uses, 165 MB, so that neither the API nor the worker has to
# download it. Only a change to this one file fetches it again.
ENV WORDFOB_BUNDLED_EMBEDDING_FOLDER=/app/embedding
COPY src/wordfob/recordings/embedding.py ./
RUN .venv/bin/python embedding.py && rm embedding.py
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable $UV_EXTRAS
ENV PATH="/app/.venv/bin:$PATH"
COPY --from=web-build /build/web/dist ./web

# Speech recognition's threads wait for each other, so on a busy computer more than one can bring
# it close to a stop. .env can ask for more.
ENV OMP_NUM_THREADS=1

# A new named volume takes the owner of the folder it covers, so these have to exist
# and belong to the server's user before the first start.
RUN useradd --system --uid 10001 --create-home wordfob \
    && install -d -o wordfob -g wordfob /data /models \
    && install -d -o wordfob -g wordfob -m 700 /backups
USER wordfob

# The name this image is published under and keeps, unlike `latest`. The server notes it, to say later
# which version to go back to. It is last because it changes with every commit.
ARG WORDFOB_THIS_IMAGE=""
ENV WORDFOB_THIS_IMAGE=$WORDFOB_THIS_IMAGE

CMD ["wordfob", "api"]
