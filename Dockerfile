FROM python:3.15-slim-bookworm@sha256:703fe652e2a2e47adbeaad9e7513221004a80f013c7c2e01a5ddccf2854c43cc

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SZL_REVIEW_DB_PATH=/tmp/szl-seismic-review.sqlite3

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/requirements.txt
COPY app.py /app/app.py
COPY review_store.py /app/review_store.py
COPY live_routes.py /app/live_routes.py
COPY command_observatory.py command_routes.py hazard_routes.py hazard_catalogues.py hazard_ifrc.py hazard_observatory.py /app/
COPY live_catalogues.py /app/live_catalogues.py
COPY seismic_observatory.py /app/seismic_observatory.py
COPY seismic_coastlines.py /app/seismic_coastlines.py
COPY SOURCE_REVISION /app/SOURCE_REVISION
COPY frontend /app/frontend
COPY data /app/data
COPY models /app/models
COPY scripts /app/scripts
COPY LICENSE RESEARCH.md /app/
RUN useradd --create-home --uid 1000 appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]
