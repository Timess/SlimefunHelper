# Helper: print a compact per-sample summary of a test-batch-mine-speed.py output file (argv[1]).
import json, re, sys
for l in open(sys.argv[1], encoding='utf-8').read().splitlines():
    if l.startswith('PROGRESS'):
        d = json.loads(l[9:]); ds = d.get('debugState') or ''
        g = lambda k: (re.search(k + r'=(\S+)', ds) or [None, '-'])[1]
        print(d['t'], d['stage'], 'tot', d['total'], 'box', sum(d['boxSand']), 'inv', d['invSand'], 'win', d['perMinWindow'],
              'drops', d['dropsLeft'], 'sk', d['skippedDrops'], 'route', g('route'), 'canc', g('cancelled'), 'closed', g('closed'),
              'pos', d['pos'])
    elif not l.startswith(('start', 'boxes', 'recorded')):
        print(l[:2500])
    else:
        print(l[:300])
