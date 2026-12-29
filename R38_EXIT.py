"""Read-only SELL diagnostics; never translates a failed quote into a fill."""
from R15_API import explain
def diagnostic(exc):
    msg=str(exc)
    from R39_DIAGNOSTIC import LABELS
    if msg in LABELS.values():return msg
    if msg in ('amount','quote identity','stale quote','quote digest','Inna pula SELL','Nieprawidłowa trasa','Brak spójnej trasy','Kwotowanie wygasło','Dynamic Swap: brak dowodu stałej trasy','STOP','budget'):
        return {'amount':'Niepoprawna lub zerowa ilość wyjściowa (brak potwierdzenia SELL)','quote identity':'Brak poprawnej odpowiedzi dla dokładnej ilości lub trasy','budget':'Oczekiwanie na budżet'}.get(msg,msg)
    if msg in ('Brak metryki slippageBps','Brak metryki feeBps','Brak metryki priceImpact'):return msg
    return explain(exc)
