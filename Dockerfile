# Built by `lk agent deploy`, run from the repo root. The agent needs more than apps/agent:
# the exam engine and Exam Definition packages (installed from source below) and the Exam
# Definitions and Items in content/ (read at start-up from FROMAGE_CONTENT_DIR).
# .dockerignore keeps everything else out of the build context.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    FROMAGE_CONTENT_DIR=/app/content
WORKDIR /app

# requirements.txt is exported from uv.lock, so the image uses the tested versions.
COPY apps/agent/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY packages/exam_definition ./packages/exam_definition
COPY packages/exam_engine ./packages/exam_engine
COPY apps/agent ./apps/agent
COPY content/exams ./content/exams
COPY content/items ./content/items
RUN pip install --no-cache-dir --no-deps \
    ./packages/exam_definition ./packages/exam_engine ./apps/agent

RUN useradd --create-home agent
USER agent

CMD ["python", "-m", "fromage_agent.worker", "start"]
