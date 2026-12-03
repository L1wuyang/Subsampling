import os, time, json, hashlib
from pathlib import Path
import numpy as np
import gains as E
import proxy as P
import sampling as SAM
METHODS=('Ridge','Landweber','Showalter','HBF','Nesterov','SOAR')


def ah(a):
    return hashlib.sha256(np.ascontiguousarray(a).view(np.uint8)).hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + str(os.getpid()) + '.tmp')
    text = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+'\n'
    for attempt in range(20):
        try:
            temporary.write_text(text, encoding='utf8')
            temporary.replace(path)
            return
        except PermissionError:
            time.sleep(.025*(attempt+1))
    raise RuntimeError('Cannot atomically save '+str(path))


def probability(w,info,r,rule):
    if rule=='UNIF':
        return np.full(len(w),r/len(w))
    if rule.startswith('POWER'):
        return E.allocation(w,info['q'],r)
    total = float(w.sum())
    mixed = np.full(len(w),1/len(w)) if total==0 else .99*w/total+.01/len(w)
    return SAM.probabilities(mixed,r)


def make_proxy(v,info,rule,sd):
    return P.state(v,info['c'],info['trace'],int(rule[5:]),sd)
