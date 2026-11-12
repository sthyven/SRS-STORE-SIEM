FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends iptables \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY firewall_api.py .
EXPOSE 8088
CMD ["python", "firewall_api.py"]
