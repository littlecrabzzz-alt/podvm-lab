FROM python:3.11-slim
RUN python -m pip install --disable-pip-version-check --no-cache-dir "opensandbox==1.2.0"
COPY check.py /check.py
USER 65534:65534
ENTRYPOINT ["python", "-u", "/check.py"]
