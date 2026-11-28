#!/usr/bin/env python3
"""Combine real logs only. No artificial measurement data or interpolated rows."""
import csv
import json
import pathlib

root=pathlib.Path(__file__).resolve().parents[1]/'results'
cols=['trial','packet_loss_percent','packets_transmitted','packets_received',
      'packets_lost','longest_interior_missing_sequence_run',
      'largest_reply_to_reply_gap_seconds','backup_path_observed','primary_path_restored',
      'probe_interval_seconds','source_log']
rows=[]
for path in sorted(root.glob('*/events_and_summary.json')):
    d=json.loads(path.read_text())
    p=d.get('probe_summary',{})
    events={e['event']:e for e in d.get('events',[])}
    rows.append({'trial':d['trial'],
                 'packet_loss_percent':p.get('packet_loss_percent'),
                 'packets_transmitted':p.get('packets_transmitted'),
                 'packets_received':p.get('packets_received'),
                 'packets_lost':p.get('packets_lost'),
                 'longest_interior_missing_sequence_run':p.get('longest_interior_missing_sequence_run'),
                 'largest_reply_to_reply_gap_seconds':p.get('largest_reply_to_reply_gap_seconds'),
                 'backup_path_observed':events.get('backup_path_observed',{}).get('yes'),
                 'primary_path_restored':events.get('primary_path_restored',{}).get('yes'),
                 'probe_interval_seconds':d['probe_interval_s'],
                 'source_log':str(path.relative_to(root))})
output=root/'all_trials.csv'
with output.open('w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
print(f'Wrote {len(rows)} actual trial rows to {output}')
if not rows:
    print('No measurements yet: empty table is intentional.')
