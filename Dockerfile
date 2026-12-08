FROM python:3.12-slim

# smartctl for the smart check, ping for ping checks
RUN apt-get update \
    && apt-get install -y --no-install-recommends smartmontools iputils-ping \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[minecraft]"

WORKDIR /data
ENV LABCAT_CONFIG=/config/config.yaml
ENTRYPOINT ["labcat"]
CMD ["run"]
