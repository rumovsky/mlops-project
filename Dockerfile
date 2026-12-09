FROM python:3.12.12-slim-bookworm AS train
WORKDIR /build
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
COPY requirements-train.txt .
RUN pip install --no-cache-dir -r requirements-train.txt
COPY data/ai4i2020.csv data/
COPY app/model.py app/model.py
COPY scripts/train.py scripts/train.py
RUN PYTHONPATH=. python scripts/train.py --data data/ai4i2020.csv --output /artifacts

FROM python:3.12.12-slim-bookworm
WORKDIR /project
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
COPY --from=train /artifacts/ artifacts/
USER 10001:10001
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
