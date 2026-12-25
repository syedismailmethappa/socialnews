# Run backend pytest suite & check health endpoint
Push-Location backend
.\.venv\Scripts\Activate.ps1
python manage.py check
pytest -v
Pop-Location
