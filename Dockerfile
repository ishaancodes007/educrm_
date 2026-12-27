# The evaluation copy for judges (docs/LIVE.md). An office uses python -m app.start instead.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2
WORKDIR /srv
COPY requirements.txt .
RUN grep -v "^pytest" requirements.txt > live.txt && pip install --no-cache-dir -r live.txt
COPY app app
RUN python -m compileall -q app && useradd --no-create-home judge
USER judge
EXPOSE 10000
CMD ["python", "-m", "app.live"]
