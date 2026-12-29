"""Age of an OBSERVED Jupiter organicScore threshold crossing.
It is not the age of a social narrative and does not qualify trend_age_min.
"""
import math
class Tracker:
    def __init__(self):self.state={}
    def observe(self,mint,score,stamp,now,threshold=70):
        if not all(type(a) in (float,int) and math.isfinite(a) for a in (score,stamp,now,threshold)) or not 0<=score<=100 or not 0<=now-stamp<=30:return None
        key=(mint,threshold);old=self.state.get(key)
        if old and stamp<=old[0]:return None
        beginning=None
        if old and 0<stamp-old[0]<=30 and score>=threshold:
            beginning=old[0] if old[1]<threshold else old[2]
        self.state[key]=(stamp,score,beginning)
        self.state={k:v for k,v in self.state.items() if 0<=now-v[0]<=60}
        if beginning is not None:return {'threshold':threshold,'age_upper_min':(now-beginning)/60,'observed_from':beginning,'observed_until':stamp,'complete_narrative':False}
        return None
