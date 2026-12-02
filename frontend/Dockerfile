FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY frontend/requirements.txt requirements.txt
RUN python -m pip install -r requirements.txt

COPY frontend/app.py frontend/app.py
COPY .streamlit/config.toml .streamlit/config.toml

EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "frontend/app.py", "--server.address", "0.0.0.0", "--server.headless", "true", "--browser.gatherUsageStats", "false"]
