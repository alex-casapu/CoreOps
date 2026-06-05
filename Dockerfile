FROM python:3.12-slim

WORKDIR /app

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl git && rm -rf /var/lib/apt/lists/*

# Python deps
COPY requirements.txt dashboard/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r dashboard/requirements.txt

# App source
COPY . .

# Build frontend (optional — skip if build/ is already committed)
# RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
#     && apt-get install -y nodejs \
#     && cd dashboard/frontend && npm ci && npm run build

EXPOSE 8000

CMD ["python", "run.py"]
