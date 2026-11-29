# slsolver backend: Flask + real Chromium under Xvfb.
# Build context must be this directory (project root).
FROM node:20-slim AS ui
WORKDIR /ui
COPY web/ui/package.json web/ui/package-lock.json* ./
RUN npm install
COPY web/ui/ ./
ARG VITE_API_BASE=""
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      chromium xvfb fonts-liberation ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*
ENV SLSOLVER_CHROME=/usr/bin/chromium
WORKDIR /app
COPY slsolver.py ./
COPY web/server.py ./web/server.py
COPY --from=ui /ui/dist ./web/ui/dist
EXPOSE 8787
ENTRYPOINT ["/usr/bin/tini", "--", "xvfb-run", "-a", "-s", "-screen 0 1920x1080x24"]
CMD ["python", "web/server.py"]
