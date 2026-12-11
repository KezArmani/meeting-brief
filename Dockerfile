FROM python:3.12-slim-bookworm AS backend
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements-backend.txt .
RUN pip install --no-cache-dir -r requirements-backend.txt
COPY pipeline.py jobs.py ./
COPY backend/ backend/
CMD ["python", "-m", "uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.12-slim-bookworm AS frontend
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api_app.py brief_view.py pipeline.py ./
COPY .streamlit/ .streamlit/
CMD ["python", "-m", "streamlit", "run", "api_app.py", "--server.address=0.0.0.0", "--server.headless=true"]
