"""Materialize the fixed 2021 roster at player grain from the extracted Hyper."""
from pathlib import Path
import csv
import hashlib
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent

def prepare():
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as h, Connection(h.endpoint, next((HERE/'inputs').glob('*.hyper'))) as db:
        players, teams = sorted(map(str, db.catalog.get_table_names('Extract')))
        sql = f'''WITH roster AS (
          SELECT p.*, t."Playoffs" FROM {players} p JOIN {teams} t ON p."Team" = t."Team"
        ), q AS (
          SELECT "Team", percentile_cont(.25) WITHIN GROUP (ORDER BY "Age") AS q1,
            percentile_cont(.5) WITHIN GROUP (ORDER BY "Age") AS med,
            percentile_cont(.75) WITHIN GROUP (ORDER BY "Age") AS q3 FROM roster GROUP BY 1
        ), w AS (
          SELECT "Team", min("Age") AS lo, max("Age") AS hi FROM roster JOIN q USING ("Team")
          WHERE "Age" BETWEEN q1-1.5*(q3-q1) AND q3+1.5*(q3-q1) GROUP BY 1
        ) SELECT "Name", "Player Code", "Age", "Team", "League", "Playoffs", q1, med, q3, lo, hi,
          dense_rank() OVER (PARTITION BY "Playoffs" ORDER BY med DESC, "Team")
          FROM roster JOIN q USING ("Team") JOIN w USING ("Team") ORDER BY "Player Code"'''
        rows = db.execute_list_query(sql)
    with (HERE/'inputs/players.csv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['Name','Player Code','Age','Team','League','Postseason','Q1','Median','Q3','Lower Whisker','Upper Whisker','Team Order','Jitter'])
        for name, code, age, team, league, playoff, *stats, rank in rows:
            writer.writerow([name,code,age,team,league,'1. Playoff Teams' if playoff else '2. No Playoffs',*stats,f'{rank:02} {team}',int.from_bytes(hashlib.sha256(code.encode()).digest()[:6], 'big') / 2**48])

if __name__ == '__main__': prepare()
