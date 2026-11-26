"""Step 1 helper: show recent rows in public.experimentation_sdkexperimentationevent (never prints keys)."""
import os, sys
import psycopg2

ident = sys.argv[1] if len(sys.argv) > 1 else None
conn = psycopg2.connect(host=os.environ.get("PGHOST", "localhost"), port=os.environ.get("PGPORT", 5432),
                        dbname=os.environ.get("PGDATABASE", "flagsmith"), user=os.environ.get("PGUSER", "postgres"),
                        password=os.environ.get("PGPASSWORD", ""))
cur = conn.cursor()
q = "SELECT event, feature_name, identifier, value, timestamp FROM public.experimentation_sdkexperimentationevent"
args = ()
if ident:
    q += " WHERE identifier = %s"; args = (ident,)
cur.execute(q + " ORDER BY timestamp DESC LIMIT 20", args)
for row in cur.fetchall():
    print(row)
