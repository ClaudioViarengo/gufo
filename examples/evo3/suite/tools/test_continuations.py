"""RC16 opt-in history. Synthetic messages only, no device required."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import adaptive
from api_activity import Tap,Call


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.cache=adaptive.Continuations()
        self.key=(15,'template','project','session')
        self.body=dict(model='demo',messages=[dict(role='user',content='a')])
        self.answer=dict(role='assistant',content='b')

    def complete(self,stream=True):
        history=self.cache.begin(self.key,self.body)
        tap=Tap(Call('/v1/chat/completions','POST'),'text/event-stream' if stream else 'application/json',history)
        reply=dict(self.answer,reasoning_content='sample')
        frame=json.dumps(dict(choices=[{('delta' if stream else 'message'):reply,'finish_reason':'stop'}])).encode()
        if stream:frame=b'data: '+frame+b'\n\ndata: [DONE]\n\n'
        tap.feed(frame[:35])
        tap.feed(frame[35:])
        tap.eof()
        self.cache.commit(history)
        self.body['messages']+=[copy.deepcopy(self.answer),dict(role='user',content='next')]

    def test_roundtrip(self):
        self.complete()
        self.complete(False)
        self.body['messages'][1].pop('reasoning_content')
        self.cache.begin(self.key,self.body)
        for n in (1,3):self.assertEqual(self.body['messages'][n]['reasoning_content'],'sample')

    def test_isolation(self):
        self.complete()
        for i in range(len(self.key)):
            other=list(self.key)
            other[i]='different'
            self.cache.begin(tuple(other),self.body)
            self.assertEqual(self.body['messages'][1],self.answer)
        for change in (dict(model='different'),dict(tools=[{}]),dict(chat_template_kwargs=dict(preserve_thinking=False)),dict(reasoning_effort='off')):
            self.cache.begin(self.key,self.body|change)
            self.assertEqual(self.body['messages'][1],self.answer)
        for index in (0,1):
            obj=copy.deepcopy(self.body)
            obj['messages'][index]['content']='edited'
            self.cache.begin(self.key,obj)
            self.assertNotIn('reasoning_content',obj['messages'][1])
        with patch.object(adaptive.time,'monotonic',return_value=1e15):
            self.cache.begin(self.key,self.body)
            self.assertEqual(self.body['messages'][1],self.answer)

    def test_explicit_and_partial(self):
        self.complete()
        self.body['messages'][1]['reasoning_content']='explicit'
        self.cache.begin(self.key,self.body)
        self.assertEqual(self.body['messages'][1]['reasoning_content'],'explicit')
        h=self.cache.begin('unfinished',self.body)
        h.observe(dict(choices=[dict(delta=dict(reasoning_content='sample'))]))
        self.cache.commit(h)
        self.assertNotIn('unfinished',self.cache.entries)

    def test_clear_during_request(self):
        h=self.cache.begin(self.key,self.body)
        h.observe(dict(choices=[dict(delta=dict(reasoning_content='sample'),finish_reason='stop')]))
        self.cache.clear()
        self.cache.commit(h)
        self.assertFalse(self.cache.entries)

    def test_tool(self):
        h=self.cache.begin(self.key,self.body)
        tool=dict(id='one',type='function',function=dict(name='read',arguments='{}'))
        h.observe(dict(choices=[dict(delta=dict(reasoning_content='sample',tool_calls=[tool]),finish_reason='tool_calls')]))
        self.cache.commit(h)
        self.body['messages'].extend([dict(role='assistant',content=None,tool_calls=[tool]),
                                      dict(role='tool',tool_call_id='one',content='result')])
        self.cache.begin(self.key,self.body)
        self.assertEqual(self.body['messages'][1]['reasoning_content'],'sample')


if __name__=='__main__':unittest.main()
