FROM mcr.microsoft.com/dotnet/sdk:8.0 AS validator
WORKDIR /build
COPY tools/ooxml-validator/ .
RUN dotnet publish -c Release -o /validator

FROM mcr.microsoft.com/dotnet/runtime:8.0-bookworm-slim AS dotnet
FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="VASY"
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV PATENT_OOXML_VALIDATOR=/opt/patent-validator/Validator.dll
COPY --from=dotnet /usr/share/dotnet /usr/share/dotnet
COPY --from=validator /validator /opt/patent-validator
RUN apt-get update && apt-get install -y --no-install-recommends libicu72 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY patent_mvp/ patent_mvp/
COPY ingestion/ ingestion/
COPY src/ src/
CMD ["python", "-m", "patent_mvp.server"]
