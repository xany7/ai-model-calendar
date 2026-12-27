from datetime import datetime, timezone
import copy
import pytest
import calendar_service as app

def test_joint_and_preview_aliases():
    events=app.read('events.json')
    models=app.event_model_keys(events)
    for vendor,name in [('Anthropic','Claude Opus 5.6'),('Anthropic','Claude Sonnet 5.6'),('阶跃星辰','Step 5'),('阶跃星辰','Step 5 Preview')]:
        assert app.model_key(vendor,name) in models
    assert app.identify('Step 5 Pro', '阶跃星辰')==('阶跃星辰','Step 5 Pro')
    assert app.identify('Step 5 of the workflow')[1] is None
    assert app.identify('StepFun launches Step 5 Preview')[1]=='Step 5 Preview'
    app.validate(events)

@pytest.mark.parametrize('reverse',[False,True])
def test_media_date_not_release(tmp_path,monkeypatch,reverse):
    monkeypatch.setattr(app,'ROOT',tmp_path)
    monkeypatch.setattr(app,'now',lambda:'2026-12-27T03:00:00+00:00')
    app.write('service.json',{'enabled':True,'lookback_days':36500,'auto_publish':True})
    source={'id':'news','vendor':None,'kind':'rss','official':False,'url':'https://example.com/feed','domains':['example.com']}
    app.write('sources.json',[source])
    app.write('events.json',[]); app.write('candidates.json',[])
    rows=[{'title':'Step 5 与 Kimi K4 对比：只是个日期','url':'https://example.com/one','raw_date':'2026-12-09T08:00:00Z','text':''},
          {'title':'Gemini Helium 对比 Kimi K4：发布的是 Flash 而非 K4','url':'https://example.com/two','raw_date':'2026-12-25T09:23:09Z','text':''}]
    monkeypatch.setattr(app,'discover',lambda _:copy.deepcopy(rows[::-1] if reverse else rows))
    app.collect()
    assert not app.read('events.json')
    cs=app.read('candidates.json')
    assert len(cs)==1 and cs[0]['model']=='Kimi K4'
    assert cs[0]['release_date'] is None and cs[0]['published_at'] is None and not cs[0]['date_verified']
    assert len(cs[0]['evidence'])==2 and {e['raw_date'] for e in cs[0]['evidence']}=={r['raw_date'] for r in rows}
    assert '是否发布' in cs[0]['summary']
