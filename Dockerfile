FROM python:3.13-slim
WORKDIR /srv
# לתמלול אמיתי: docker build --build-arg REQS=requirements-voice.txt
ARG REQS=requirements.txt
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r $REQS
COPY app app
COPY data data
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV APP_ENV=production DB_PATH=/data/app.db PRIORITY_OUTBOX=/data/outbox MEDIA_DIR=/data/media
CMD ["sh", "-c", "uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
