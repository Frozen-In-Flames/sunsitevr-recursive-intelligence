FROM python:3.12-slim
WORKDIR /app
COPY src ./src
COPY web ./web
COPY LICENSE README.md ./
ENV PYTHONPATH=/app/src BUNDLE_DB=/data/bundle.db BUNDLE_PORT=8787
VOLUME /data
EXPOSE 8787
CMD ["python3", "-m", "recursive_intelligence.server"]
