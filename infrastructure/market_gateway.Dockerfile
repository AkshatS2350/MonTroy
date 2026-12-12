FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY packages ./packages
COPY services/market_gateway ./services/market_gateway
USER 65534:65534
CMD ["python", "-m", "uvicorn", "services.market_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
