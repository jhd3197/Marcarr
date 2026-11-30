# Minimal image so a simulate_dev_push dry run can exercise the docker-only
# dev-image path. The workflow builds this and never pushes it.
FROM python:3.12-alpine
WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir .
EXPOSE 8099
CMD ["python", "-m", "fixtureapp", "serve", "--host", "0.0.0.0"]
