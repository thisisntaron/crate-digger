FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir ytmusicapi
WORKDIR /app
COPY queue_server.py setup_headers.py ./
RUN useradd -u 1000 -m app && mkdir /data && chown app /data
USER app
VOLUME /data
EXPOSE 8099
CMD ["python", "queue_server.py"]
