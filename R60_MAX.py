"""Diagnostic-only helpers; none alter admission, risk limits or paper balances."""
from itertools import combinations
from collections import Counter

def quorum_diagnostic(responses,accounts):
    slots={p:v[0] for p,v in responses.items()}
    same_slot=[]; same_data=[]
    for a,b in combinations(responses,2):
        sa,ra=responses[a];sb,rb=responses[b]
        if sa==sb:same_slot.append([a,b])
        if all(k in ra and k in rb and ra[k]==rb[k] for k in accounts):same_data.append([a,b])
    code='RPC_QUORUM_UNAVAILABLE' if len(slots)<2 else 'RPC_NO_EXACT_SLOT' if not same_slot else 'RPC_ACCOUNT_DISAGREEMENT' if not any(x in same_data for x in same_slot) else 'RPC_OTHER_PROOF_FAILED'
    return dict(code=code,slots=slots,exact_slot_pairs=same_slot,equal_reserve_pairs=same_data,qualified=False)

def blocker_summary(report):
    """Count unique pools affected by each gate, not 11 repeated decisions."""
    groups=Counter()
    for row in report.get('last_scanner_rows',[]):
        fields={d['field'] for d in row['details'] if d['status'] in ('MISSING','VETO','FAIL')}
        for field in fields:groups[field]+=1
    return {'pairs':len(report.get('last_scanner_rows',[])),
            'blocked_pairs_by_field':dict(sorted(groups.items())),
            'qualification_not_inferred':True}

def research_order(rows,attempts,kind):
    """Stable order within each lane, so a failed head cannot starve the rest."""
    return sorted(rows,key=lambda r:attempts.get((kind,r['pairAddress'],r['baseToken']['address']),-1e30))
