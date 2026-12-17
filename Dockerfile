FROM oven/bun:1-slim AS bun
FROM python:3.12-slim

ENV PUMZIKA_DOCKER=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production
WORKDIR /app

COPY requirements/base.txt requirements/production.txt ./requirements/
RUN pip install -r requirements/production.txt
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
RUN useradd --uid 10001 --create-home appuser \
    && mkdir media staticfiles && chown appuser:appuser media staticfiles
COPY . .
USER appuser
EXPOSE 8000
CMD ["sh", "-ec", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 120 --access-logfile -"]
