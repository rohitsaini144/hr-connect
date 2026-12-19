"""Run the whole test suite against a real, throw-away PostgreSQL (embedded via the `pgserver` package).
   pip install pgserver "psycopg[binary]"  then:  python tests/run_on_postgres.py
To test your own Supabase project instead, set HRC_TEST_PG_URL yourself (it WIPES the public schema, so use a test project)."""
import os
import subprocess
import sys
import tempfile

import pgserver

here = os.path.dirname(os.path.abspath(__file__))
srv = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode="stop")
env = dict(os.environ, HRC_TEST_PG_URL=srv.get_uri())
code = subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", here, "-p", "test_*.py"], env=env)
srv.cleanup()
sys.exit(code)
