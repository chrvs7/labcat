FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

WORKDIR /data
ENV LABCAT_CONFIG=/config/config.yaml
ENTRYPOINT ["labcat"]
CMD ["run"]
