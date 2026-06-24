# Image for the Python API server and the Python MQTT agent.
FROM python:3.12-slim

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# App code.
COPY pyproject.toml ./
COPY server ./server
COPY agent ./agent

EXPOSE 8000

# Default: run the API server. The agent service overrides this command.
CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
