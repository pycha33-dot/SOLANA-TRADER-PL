"""Pure candidate selection; quote validation is not transaction simulation."""
from decimal import Decimal
def matching_quote(quotes,q,state,now):
    from R16_PRO import quote_fields,pinned_pair
    mint=q['baseToken']['address']
    proofs=quotes.get(mint,{}).get('buy',{})
    for x in state['strategies'].values():
        if not x.get('enabled'):continue
        try:
            n=int(Decimal(str(x['buy']))*1000000)
            p=proofs[str(n)]
            quote_fields(p,mint,n,now)
            if pinned_pair(p,mint,q['pairAddress']):return True
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):continue
    return False

def rule_input(q,e,now):
    """Preserve direct market fields; expiring provider reports retain no rule power."""
    from R26_PROOFS import fresh
    candidate=dict(q,_r36_eval_now=now,evidence=dict(e),provenance=dict(q.get('provenance',{})),r9_metrics=dict(q.get('r9_metrics',{})))
    # Recalculate pair age at the evaluation/commit instant. Existing
    # stored thresholds are hours internally; the UI converts minutes.
    if 'pairCreatedAt' in q:
        import math
        created=q['pairCreatedAt']
        if type(created) in (int,float) and math.isfinite(created) and 0<created<=now*1000 and ('_capture_received' not in q or fresh(q['_capture_received'],now)):
            candidate['evidence']['age_minutes']=(now-created/1000)/60
        else:candidate['evidence'].pop('age_minutes',None)
    prov=candidate['provenance']
    for k in list(prov):
        if not fresh(prov[k].get('received'),now):
            if k=='pullback_pct':candidate['r9_metrics'].pop(k,None)
            if k=='market_cap_usd' and 'market_cap_usd' not in e:candidate.pop('marketCap',None)
            prov.pop(k)
    return candidate
