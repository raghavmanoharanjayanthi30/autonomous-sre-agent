FROM python:3.11-slim

# Install system dependencies for PostgreSQL
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# EXPOSE is just documentation for other engineers
EXPOSE 8000

# We keep the app listening on 8000 INTERNALLY
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]