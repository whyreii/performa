# Performa API — container image for Google Cloud Run.
#
# The service is a FastAPI ASGI app. Everything it reads at runtime lives inside
# `backend/`; the repo root carries no runtime assets (all path resolution is
# `Path(__file__)`-relative).
#
# The trained Random Forest (`backend/ml/models/rf_model.joblib`) is deliberately
# gitignored (.gitignore:10), so a fresh clone does not contain it and the image
# must build it. `python -m backend.ml.train` is fully deterministic — the dataset
# (np.random.default_rng), both splits (train_test_split random_state) and the
# classifier (RandomForestClassifier random_state) are all seeded from
# RANDOM_STATE — so every build produces the same model.

FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Dependencies first, so the slow pip layer caches independently of the code.
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# `backend` is a PEP 420 namespace package (no __init__.py), so /app must stay the
# working directory for `backend.main:app` and `backend.ml.train` to resolve.
COPY backend/ ./backend/

# Produce the gitignored model at build time. Without this step the
# risk-explanation, monthly-rollup and regularization endpoints all fail with 503
# ("AI risk model is unavailable").
RUN python -m backend.ml.train

# Cloud Run injects PORT (its default is 8080). `exec` keeps uvicorn as PID 1 so
# it receives SIGTERM and shuts down gracefully.
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT}"]
