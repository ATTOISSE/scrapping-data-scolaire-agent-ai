FROM python:3.11-slim
WORKDIR /app
COPY . /app
RUN apt-get update && apt-get install -y wget gnupg ca-certificates --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt
# install playwright deps and browsers
RUN python -m playwright install --with-deps
ENV PYTHONUNBUFFERED=1
CMD ["python", "agent_main.py"]