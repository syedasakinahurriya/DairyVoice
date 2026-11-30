FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --default-timeout=100 --retries 5 --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY frontend frontend
WORKDIR /app/backend
ENV DAIRYVOICE_DB=/app/backend/demo.db
EXPOSE 8000
CMD ["sh", "-c", "python seed_demo.py && uvicorn main:app --host 0.0.0.0 --port 8000"]
