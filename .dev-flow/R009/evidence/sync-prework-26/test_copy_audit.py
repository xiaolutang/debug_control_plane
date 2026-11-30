import sys,asyncio,unittest
sys.path.insert(0,'/private/tmp/r009-sync-prework')
from sync import CapabilitySync,Unavailable
class BreakOnOutput:
 def __deepcopy__(self,memo): raise RuntimeError('output copy failure')
class BreakOnSecondCopy:
 def __deepcopy__(self,memo): return BreakOnOutput()
class AuditCopy(unittest.IsolatedAsyncioTestCase):
 async def test_output_copy_failure_becomes_unavailable_and_invalidates(self):
  async def fetch(*_): return 1, {'payload':BreakOnSecondCopy()}
  s=CapabilitySync('A',fetch,lambda _:None)
  try:
   await s.connect(1)
   try: await s.refresh()
   except Exception as e: self.assertIsInstance(e,Unavailable)
   else: self.fail('expected failure')
   with self.assertRaises(Unavailable): s.current()
  finally: await s.close()
 async def test_current_copy_failure_invalidates_all_following_reads(self):
  class CopyLimit:
   calls=0
   def __deepcopy__(self,memo):
    type(self).calls+=1
    if type(self).calls >= 3: raise RuntimeError('read copy failure')
    return type(self)()
  async def fetch(*_): return 1, {'payload':CopyLimit()}
  s=CapabilitySync('A',fetch,lambda _:None)
  try:
   await s.connect(1)
   self.assertEqual(1,(await s.refresh())[0])
   with self.assertRaises(Unavailable): s.current()
   with self.assertRaises(Unavailable): s.current()
  finally: await s.close()
 async def test_output_copy_failure_can_recover_on_next_snapshot(self):
  calls=0
  async def fetch(*_):
   nonlocal calls
   calls+=1
   return (1, {'payload':BreakOnSecondCopy()}) if calls==1 else (2, {'payload':['safe']})
  s=CapabilitySync('A',fetch,lambda _:None)
  try:
   await s.connect(1)
   with self.assertRaises(Unavailable): await s.refresh()
   self.assertEqual((2,{'payload':['safe']}),await s.refresh())
  finally: await s.close()
