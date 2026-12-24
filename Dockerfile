# Stage 1: Build frontend assets
FROM node:24-bookworm-slim AS frontend_builder
RUN apt update && apt install -y curl bash
COPY src /app/src

WORKDIR /app/src/static/css
RUN rm -f tailwindcss
RUN curl -sL daisyui.com/fast | bash

# Build React app
COPY react_vite /app/react_vite
WORKDIR /app/react_vite
RUN --mount=type=cache,target=/root/.npm npm ci
# SENTRY_RELEASE (the same short git SHA later injected at runtime as BUILD_ID, see
# live_tracking_map/settings.py) tags the uploaded sourcemaps so a production JS error's release
# tag matches what Sentry has artifacts for. The auth token is a BuildKit secret (never a build
# ARG - those persist in image layer history) and optional (`required=false`) so a local
# `docker build` with no Sentry access still succeeds; the vite plugin itself also no-ops without
# a token, so an empty value here is safe either way.
ARG SENTRY_RELEASE
RUN --mount=type=secret,id=sentry_auth_token,required=false \
    SENTRY_RELEASE=${SENTRY_RELEASE} SENTRY_AUTH_TOKEN="$(cat /run/secrets/sentry_auth_token 2>/dev/null || true)" npm run build

# Build Astro marketing site
COPY airsports_static /app/airsports_static
WORKDIR /app/airsports_static
RUN --mount=type=cache,target=/root/.npm npm ci
RUN npm run build

# Install tailwind and DaisyUI and build CSS
COPY src /app/src
COPY tailwind.config.js /app/
COPY package.json package-lock.json /app/
WORKDIR /app
RUN npm ci
WORKDIR /app/
RUN chmod 755 src/static/css/tailwindcss
RUN src/static/css/tailwindcss -i src/static/css/input.css -o src/static/css/output.css --minify

# Stage 2: Build python dependencies
FROM python:3.13-slim-bookworm AS python_builder
ENV PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get -y install --no-install-recommends \
    build-essential \
    cmake \
    git \
    # libproj-dev \
    proj-data proj-bin \
    # libgdal-dev \
    # libgeos-dev \
    default-libmysqlclient-dev \
    pkg-config
COPY requirements.txt /
RUN --mount=type=cache,target=/root/.cache/pip \
    pip wheel --wheel-dir /wheels cython shapely -r /requirements.txt

# Stage 2b: Fetch the model that removes the background of profile pictures (u2net_human_seg, Apache-2.0, from the U-2-Net
# project). It is part of the image so that no pod depends on GitHub while running. The build fails if the file is not
# the one with this SHA-256. rembg looks for it in <PICTURE_BACKGROUND_MODEL_DIR>/models/<model name>/<model name>.onnx.
FROM python:3.13-slim-bookworm AS model_fetcher
ARG PICTURE_BACKGROUND_MODEL_URL=https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx
ARG PICTURE_BACKGROUND_MODEL_SHA256=01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c
RUN mkdir -p /rembg/models/u2net_human_seg \
    && python -c "import urllib.request, sys; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
        "$PICTURE_BACKGROUND_MODEL_URL" /rembg/models/u2net_human_seg/u2net_human_seg.onnx \
    && echo "$PICTURE_BACKGROUND_MODEL_SHA256  /rembg/models/u2net_human_seg/u2net_human_seg.onnx" | sha256sum -c -

# Stage 3: Setup runtime environment
FROM python:3.13-slim-bookworm AS tracker_base
ENV PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib \
    PICTURE_BACKGROUND_MODEL_DIR=/opt/rembg \
    LC_ALL=C.UTF-8 \
    LANG=C.UTF-8

###### SETUP BASE INFRASTRUCTURE ######
RUN ln -snf /usr/share/zoneinfo/UTC /etc/localtime && echo UTC > /etc/timezone && \
    apt-get update \
    && apt-get -y install --no-install-recommends \
    libmariadb3 ca-certificates gnupg \
    && apt-get autoremove -y \
    && apt-get clean -y \
    && rm -rf /usr/bin/python3* /usr/lib/python3.11 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system django \
    && useradd --system -m -u 200 -g django -s /bin/bash django

###### INSTALL PYTHON PACKAGES ######
RUN --mount=type=bind,from=python_builder,source=/wheels,target=/wheels \
    pip install --no-cache-dir --no-index --find-links=/wheels /wheels/* \
    # firebase-admin pulls in googleapiclient only for its http/auth/error
    # utilities (never googleapiclient.discovery), so the ~99MB of bundled
    # Google API discovery documents under discovery_cache/documents are
    # dead weight - nothing in this codebase calls discovery.build().
    && rm -rf /usr/local/lib/python3.13/site-packages/googleapiclient/discovery_cache/documents
        
###### SETUP APPLICATION INFRASTRUCTURE ######
# Only importnavigationtask.json is needed, by
# display/tests/test_navigation_task_data.py::TestImportSerialiser::test_doc_example
COPY documentation/importnavigationtask.json /documentation/
COPY config /config
COPY --chown=django:django wait-for-it.sh config/gunicorn.sh config/daphne.sh config/asgi.sh /
RUN chmod 755 /gunicorn.sh /wait-for-it.sh /daphne.sh /asgi.sh


###### INSTALL APPLICATION ######
# Copy built assets and source code from builder stage
COPY --chown=django:django src /src
COPY --chown=django:django --from=frontend_builder /app/assets_vite /assets_vite
COPY --chown=django:django --from=frontend_builder /app/airsports_static/dist /marketing_dist
COPY --chown=django:django react_vite/src/routes.json /react_vite/src/
# The background removal model (see the model_fetcher stage). Read-only for the worker, which runs as django.
COPY --from=model_fetcher /rembg /opt/rembg
RUN test -s /opt/rembg/models/u2net_human_seg/u2net_human_seg.onnx && chmod -R a+rX /opt/rembg
COPY --chown=django:django --from=frontend_builder /app/src/static/css/output.css /src/static/css

WORKDIR /src



RUN mkdir /logs /static
RUN chown django /logs /static
WORKDIR /src

USER django
# Force font cache generation. Must run as django (uid 200), the user the
# container actually runs as - building this as root left /tmp/matplotlib
# root-owned and unwritable by django, so the cache was silently discarded
# and rebuilt from scratch on every pod start (~50s of every startup).
RUN python -c "import matplotlib"
# Remove Tailwind source files that cause ManifestStaticFilesStorage to fail
RUN rm -f /src/static/css/tailwindcss /src/static/css/input.css
# collectstatic loads the production settings, which refuse to start without a SECRET_KEY of their own. Nothing is
# signed here, so a throwaway key scoped to this one command (not an ENV of the image) is enough.
RUN COLLECT_LOCAL=1 SECRET_KEY=collectstatic-build-only python3 manage.py collectstatic --noinput
