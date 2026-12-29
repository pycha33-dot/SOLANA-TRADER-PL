from decimal import Decimal, ROUND_HALF_UP

def stats(s):
    # Only actual recorded PAPER sell events, not unrealized or missing quotes.
    sales=[]
    for row in s.get('history',[]):
        e=row.get('event',[])
        if len(e)>=7 and isinstance(e[0],str) and e[0].startswith('SELL'):
            sales.append(Decimal(str(e[5])))
    writeoffs=[Decimal(str(row["event"][5])) for row in s.get("history",[]) if len(row.get('event',[]))>=7 and row['event'][0]=='WRITE_OFF_PAPER']
    total=sum(sales,Decimal(0))+sum(writeoffs,Decimal(0))
    return {'realized_usd':str(total.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)), 'sell_events':len(sales),'positive_sell_pct':round(100*sum(v>0 for v in sales)/len(sales),2) if sales else None}
