FROM python:3.12-slim
WORKDIR /app
COPY auditor.py /app/auditor.py
COPY notifier.py /app/notifier.py
COPY miner_monitor.py /app/miner_monitor.py
USER 10001:10001
ENTRYPOINT ["python", "/app/auditor.py"]
CMD ["run", "--config", "/config/config.json", "--db", "/data/history.sqlite3"]
