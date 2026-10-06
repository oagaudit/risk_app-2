@echo First run: creating virtual environment and installing packages...
cd /d %~dp0
if not exist .venv (
  echo First run: creating virtual environment and installing packages...
  python -m venv .venv
  call .venv\Scripts\activate
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate
)
streamlit run app.py
