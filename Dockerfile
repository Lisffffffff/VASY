FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY patent_mvp/ patent_mvp/
COPY ingestion/ ingestion/
COPY src/ src/
RUN mkdir /state
CMD ["python", "-m", "patent_mvp.server"]
