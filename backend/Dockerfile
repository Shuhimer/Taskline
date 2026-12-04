FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi \
    && pip install --no-cache-dir -r requirements.txt
COPY --chmod=644 *.py *.sql ./
RUN useradd --system app && mkdir -p /var/lib/taskline/documents && chown app /var/lib/taskline/documents
USER app
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
