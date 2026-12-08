FROM python:3.13-alpine3.24
COPY view.py /view.py
USER 65534:65534
ENTRYPOINT ["python", "-I", "-B", "/view.py"]
