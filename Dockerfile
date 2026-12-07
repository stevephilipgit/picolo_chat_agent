FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /app/data /app/agent_data
EXPOSE 8000 8081
CMD ["sh", "-c", "uvicorn mock_server.main:app --host 0.0.0.0 --port 8000 & exec uvicorn agent.api:app --host 0.0.0.0 --port 8081"]
