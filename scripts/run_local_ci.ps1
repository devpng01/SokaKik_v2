# scripts/run_local_ci.ps1
param()
python -m pip install --upgrade pip
pip install -r requirements.txt 2>$null || echo "no requirements.txt"
pip install pytest requests
python scripts/create_job_runs_table.py
python -m pytest -q
