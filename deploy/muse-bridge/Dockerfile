FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

# schema.sql is read next to task_queue.py at runtime
COPY bridge.py task_queue.py schema.sql ./

# the named volume copies this ownership on first mount; Byte's api (also uid 10001) shares it
RUN useradd --system --no-create-home --uid 10001 bridge \
    && mkdir -p /data/muse && chown bridge /data/muse
USER bridge

EXPOSE 8765
CMD ["python", "bridge.py"]
