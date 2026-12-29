FROM openpolicyagent/opa:1.0.1-static AS opa
FROM python:3.12-slim
COPY --from=opa /opa /usr/local/bin/opa
WORKDIR /app
COPY pyproject.toml ./
COPY gateway ./gateway
RUN pip install --no-cache-dir . && useradd --create-home appuser && mkdir /app/data && chown appuser /app/data
COPY config ./config
COPY fixtures ./fixtures
COPY policies/authz.rego policies/data.json ./policies/
USER appuser
CMD ["uvicorn", "gateway.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
