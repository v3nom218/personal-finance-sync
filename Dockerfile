FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY plaid_sync.py .

RUN useradd -r -u 1000 app && mkdir /data && chown app /data
USER app

CMD ["python", "-u", "plaid_sync.py"]
