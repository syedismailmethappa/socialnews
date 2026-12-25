FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-noto-core \
    fonts-noto-extra \
    fonts-dejavu-core \
    libraqm0 \
    libharfbuzz0b \
    libfribidi0 \
    libfreetype6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Verify bundled Noto fonts & complex-script shaping engine during Docker build
RUN python -c "from apps.templates.font_engine import get_font_diagnostics; d = get_font_diagnostics(); print(d); assert d['complex_scripts_ready'], f'Complex script shaping unavailable: {d}'"

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "120"]
