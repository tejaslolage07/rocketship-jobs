FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 app \
 && mkdir -p /srv && chown app /srv

USER app
WORKDIR /app
COPY --chown=app server.py .

ENV PYTHONUNBUFFERED=1 PORT=8080 REPO_DIR=/srv/repo
EXPOSE 8080
CMD ["python", "server.py"]
