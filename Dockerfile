FROM python:3.12-slim

# 时区：所有时间戳按东八区记录（slim 镜像默认 UTC 会差 8 小时）
ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY run.py ./
COPY app/ ./app/

RUN mkdir -p /app/data/photos /app/exports

# SQLite（data/chargemap.db）与上传照片（data/photos）挂载持久化，重建容器数据不丢
VOLUME ["/app/data", "/app/exports"]

EXPOSE 8510

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8510/api/now', timeout=4)" || exit 1

CMD ["python", "run.py"]
