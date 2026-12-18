FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends cups-ipp-utils \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m printuser
WORKDIR /app
COPY print_service.py print-job.test /app/

RUN mkdir -p /tmp/ipp && chown printuser:printuser /tmp/ipp
ENV TMPDIR=/tmp/ipp
USER printuser

EXPOSE 8080
CMD ["python3", "print_service.py"]
