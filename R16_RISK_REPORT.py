"""Pure negative report parser; safe to import in the network collector."""
GP_FLAGS=('non_transferable','freezable','closable','mintable','transfer_fee_upgradable','default_account_state_upgradable','balance_mutable_authority','transfer_hook_upgradable')
def goplus_negative(report):
    """Only explicit flags. Unknown/additional fields never give a PASS."""
    if not isinstance(report,dict):return []
    def yes(v):
        if isinstance(v,dict):v=v.get('status')
        return v is True or (type(v) in (str,int) and str(v)=='1')
    flags=[k for k in GP_FLAGS if yes(report.get(k))]
    creators=report.get('creator',[])
    if isinstance(creators,list) and any(isinstance(c,dict) and yes(c.get('malicious_address')) for c in creators):flags.append('malicious_creator')
    return flags
