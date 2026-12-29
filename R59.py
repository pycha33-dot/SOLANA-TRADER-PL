"""Offline policy manager on R58. No live market or PRO release."""
from R58 import Engine, num
from R20_FILTERS import SPEC, defaults, validate, evaluate
class Manager(Engine):
 def add(self,name):
  k=super().add(name); self.configure(k,'STANDARD',defaults('STANDARD'));return k
 def configure(self,k,profile,filters):
  validate(profile,filters)
  def f(s):
   x=s['strategies'][k];x.update(profile=profile,filters=filters);s.setdefault('policy_audit',[]).append({'strategy':k,'profile':profile,'filters':filters})
  self.change(f)
 def inspect(self,k,evidence):
  x=self.read()['strategies'][k];return evaluate(x['filters'],evidence)
 def tick(self,event,quotes):
  # Existing R58 gate is not a trusted evidence adapter. Keep execution blocked
  # rather than silently ignoring per-strategy policies.
  raise PermissionError('R59: policy manager offline; execution integration not released')
