# Disruption Pal web app image (built by Cloud Build, run on GKE).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ .

# Collect static files for WhiteNoise. Settings refuse DEBUG off without a
# secret key, so give a throwaway one that exists only during this step.
RUN DJANGO_DEBUG=0 DJANGO_SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput

# Don't run as root.
RUN useradd --create-home --uid 10001 app
USER 10001

EXPOSE 8000
# 2 processes x 4 threads per pod; scale out with more pods (HPA), not bigger ones.
CMD ["gunicorn", "Project.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "2", "--threads", "4", \
     "--timeout", "30", \
     "--access-logfile", "-"]
