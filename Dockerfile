FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1

ENV PYTHONUNBUFFERED=1

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 10001 tomato \
    && mkdir -p /data \
    && chown -R tomato:tomato /data

COPY --chown=tomato:tomato *.py ./

COPY --chown=tomato:tomato schema.sql ./

USER tomato

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]