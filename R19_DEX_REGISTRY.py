"""Owner-based recognition only; recognition is not reserve qualification."""
PROGRAMS={
'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C':'Raydium CPMM',
'675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8':'Raydium AMM v4',
'CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK':'Raydium CLMM',
'LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo':'Meteora DLMM',
'Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB':'Meteora DAMM v1',
'cpamdpZCGKUy5JxQXB4dcpGPiikHawvSWAd6mEn1sGG':'Meteora DAMM v2',
'whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc':'Orca Whirlpool',
'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA':'PumpSwap'}
class UnsupportedPool(ValueError):
 pass
def recognize(account):
 if not isinstance(account,dict) or account.get('executable') is not False or not isinstance(account.get('owner'),str):raise ValueError('invalid pool account')
 return PROGRAMS.get(account['owner'],'UNKNOWN')
def require_cpmm(account):
 kind=recognize(account)
 if kind!='Raydium CPMM':raise UnsupportedPool(kind+' / reserve decoder unavailable')
 return kind
