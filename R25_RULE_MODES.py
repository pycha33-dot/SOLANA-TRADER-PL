"""One authoritative rule selection for PAPER execution, scheduling and diagnostics."""
def enabled_indices(x):
    definitions=x.get('definition',{}).get('rules',[])
    if x.get('r24_rules_enabled',True) is False:return []
    off=x.get('r25_rules_off',[])
    return [i for i in range(len(definitions)) if i not in off]

def disabled_indices(x):
    return [i for i in range(len(x.get('definition',{}).get('rules',[]))) if i not in enabled_indices(x)]

def active_rules(x):
    return [x['definition']['rules'][i] for i in enabled_indices(x)]

def select_results(x,results):
    return [row for i,row in enumerate(results) if i in enabled_indices(x)]
