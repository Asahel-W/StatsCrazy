FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build -- --base=/static/frontend/

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY app/requirements.txt app/requirements-production.txt ./
RUN pip install --no-cache-dir -r requirements-production.txt
COPY app/ ./
COPY --from=frontend /build/dist ./frontend-dist
RUN DJANGO_ENV=development USE_SQLITE_FOR_TESTS=1 python manage.py collectstatic --noinput
ENV DJANGO_ENV=production
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "footballtracker.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--timeout", "45", "--no-control-socket", "--access-logfile", "-"]
