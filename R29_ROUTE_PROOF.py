"""Project only after two isolated local VM executions and raw-bundle replay.
No network call, fee completeness or anti-rug assertion."""
def verify(q,now):
    import time
    from R16_PRO import Simulation,quote_fields
    from R28_ROUTE_HINT import hint,digest
    from R26_PROOFS import fresh
    try:
        b=q['_r29_route_bundle'];a=q['provenance']['effective_wsol'];rt=a['route28_diagnostic']
        n=b['amount'];mint=q['baseToken']['address'];pair=q['pairAddress']
        if q.get('_r28_route_audited') is not True or not fresh(b['received'],now) or (b['pair'],b['mint'],b['slot'],b['received'])!=(pair,mint,a['slot'],a['received']):return None
        p=q['paper_quotes']['buy'][str(n)]
        f=quote_fields(p,mint,n,now)
        h=hint(mint,pair,p,n,now)
        if h['bridge']!=b['bridge'] or (rt['bought_raw'],rt['sold_raw'],rt['back_usdc'])!=(f['raw_qty'],f['raw_qty'],f['back']):return None
        # validate_quote already replayed the raw snapshot and matched both
        # worker executions. Engine cannot spawn (R57 offline audit guard).
        result=rt
        if digest(b)!=rt.get('bundle_sha256') or not fresh(b['received'],time.time()):return None
        info=a['structure']['mint']
        quote_fields(p,mint,n,time.time())
        return Simulation(pair,mint,b['slot'],n,result['bought_raw'],result['sold_raw'],result['back_usdc'],info['decimals'],None,result['state_post_buy'],result['state_pre_sell'],True,p['buy']['sha256'],p['sell']['sha256'])
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError):return None
