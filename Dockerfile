FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts/serve_siftingio_dashboard.py ./scripts/serve_siftingio_dashboard.py
COPY dashboard ./dashboard
RUN python -m pip install --no-cache-dir .
ENV SILENT_EDGE_DASHBOARD_HOST=0.0.0.0
ENV SILENT_EDGE_DASHBOARD_PORT=8765
EXPOSE 8765
CMD ["python", "scripts/serve_siftingio_dashboard.py"]
