FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
COPY pyproject.toml ./
RUN uv pip install --system --no-cache-dir .

FROM python:3.12-slim
WORKDIR /app
COPY --from=build /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
RUN addgroup --system --gid 1000 user \
    && adduser --system --uid 1000 --ingroup user --disabled-password --home /home/user user
COPY connector ./connector
USER user
ENV PORT=8000
EXPOSE 8000
CMD ["python", "-m", "connector"]
