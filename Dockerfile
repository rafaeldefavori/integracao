FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL https://packages.microsoft.com/config/debian/12/packages-microsoft-prod.deb -o /tmp/repo.deb \
    && dpkg -i /tmp/repo.deb && rm /tmp/repo.deb && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 libdmtx0b tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY integracao/ integracao/
COPY sql/ sql/
RUN install -d -o 65534 -g 65534 -m 0700 /var/lib/sabin /var/lib/requisicoes
USER 65534:65534
CMD ["uvicorn", "integracao.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
