Render deployment
Upload index.html, server.py, requirements.txt to repository root.
Python 3; build: pip install -r requirements.txt
Start: gunicorn server:app
Set FAMILY_PASSWORD, SESSION_SECRET, DATABASE_URL (internal PostgreSQL URL).
Use Free web service and database in same region. Do not commit secrets.
Shared password does not authenticate individual identities. Product previews depend on Microlink and retailer access.
