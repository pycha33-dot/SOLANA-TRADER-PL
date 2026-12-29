"""Allowlisted Jupiter error classification; no arbitrary remote texts or secrets."""
import json
LABELS={
 'NO_ROUTES_FOUND':'Brak trasy Jupiter',
 'COULD_NOT_FIND_ANY_ROUTE':'Brak trasy Jupiter',
 'TOKEN_NOT_TRADABLE':'Token niedostępny w trasowaniu Jupiter',
 'MARKET_NOT_FOUND':'Rynek niedostępny w trasowaniu Jupiter',
 'ROUTE_PLAN_DOES_NOT_CONSUME_ALL_THE_AMOUNT':'Trasa nie obsługuje całej ilości',
 'AMOUNT_TOO_SMALL':'Ilość poniżej minimum',
 'INVALID_AMOUNT':'Nieprawidłowa ilość',
}
def classify(payload):
    if not isinstance(payload,dict):return None
    for k in ('errorCode','code','error','message','errorMessage'):
        v=payload.get(k)
        if isinstance(v,str):
            if v in LABELS:return LABELS[v]
            low=v.strip().lower()
            if low in ('no routes found','could not find any route','no route found'):return LABELS['NO_ROUTES_FOUND']
            if low in ('amount too small','input amount too small'):return LABELS['AMOUNT_TOO_SMALL']
    return None

def http_error(exc):
    try:
        raw=exc.read(16385)
        if len(raw)<=16384:
            label=classify(json.loads(raw))
            if label:exc.r15_safe='HTTP 400 • '+label
    except (ValueError,TypeError,OSError,AttributeError):pass
    finally:
        try:exc.close()
        except (OSError,AttributeError):pass
