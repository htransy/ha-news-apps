FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt /app/
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY app /app/app
COPY run.sh /run.sh
RUN chmod 0755 /run.sh

CMD ["/run.sh"]
