"""Production server settings. Start with:  gunicorn -c gunicorn.conf.py 'hrconnect:create_app()'"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))      # each worker holds a few database connections: keep this small on Supabase
threads = int(os.environ.get("HRC_THREADS", "4"))
worker_class = "gthread"
timeout = 60
graceful_timeout = 30
keepalive = 5
preload_app = True          # the app builds the schema and runs migrations once, before workers start
max_requests = 2000         # recycle workers now and then to keep memory flat
max_requests_jitter = 200
accesslog = "-"
errorlog = "-"
# The path only: query strings can hold candidate names or emails typed into search boxes, so they never reach the logs.
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(b)s %(L)ss'
limit_request_line = 4094
limit_request_fields = 50
