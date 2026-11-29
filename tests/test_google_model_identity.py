from datetime import date
import pytest

import calendar_service as app


@pytest.mark.parametrize('suffix', ['Argon', 'Carbon', 'Hydrogen', 'Neon'])
def test_exact_named_models_keep_distinct_model_ids(suffix):
    canonical = 'Gemini 4 ' + suffix
    for alias in [canonical, f'gemini-4-{suffix.lower()}', f'Gemini‑4 {suffix.upper()}']:
        assert app.identify('Introducing '+alias, 'Google') == ('Google', canonical)
    assert app.model_key('Google', canonical) != app.model_key('Google', 'Gemini 4')
    assert app.identify('Introducing Gemini 3.8 Flash', 'Google')[1] == 'Gemini 3.8 Flash'


@pytest.mark.parametrize('name', ['gemini-4-neon-cyber-permissive', 'Gemini 4 Hydrogen', 'Gemini 3.8 Live'])
def test_do_not_mislabel_out_of_scope_model_as_standard_release(name):
    title = 'Introducing '+name
    assert app.classify({'title': title}, {'vendor':'Google','official':True}, date(2026,11,29)) is None


def test_corrected_legacy_argon_uid_cannot_duplicate_on_collect_or_manual_review(tmp_path, monkeypatch):
    monkeypatch.setattr(app,'ROOT',tmp_path)
    legacy_uid='025c6065a8426119c01f'
    model='Gemini 4 Argon'
    app.write('events.json',[{'id':legacy_uid,'vendor':'Google','model':model,'release_date':'2026-10-01'}])
    source={'id':'google-models','vendor':'Google','official':True,'kind':'rss',
            'url':'https://blog.google/rss/','domains':['blog.google']}
    app.write('service.json',{'enabled':True,'lookback_days':36500,'auto_publish':True})
    app.write('sources.json',[source])
    url='https://blog.google/argon-launch/'
    item={'title':'Introducing '+model,'url':url,'raw_date':'2026-11-27',
          'detail_verified':True,'date_verified':True,'text':'Our frontier flagship model is available now.'}
    monkeypatch.setattr(app,'discover',lambda _: [item])
    app.collect()
    assert [e['id'] for e in app.read('events.json')]==[legacy_uid]
    assert app.read('candidates.json')==[]
    app.write('candidates.json',[{'id':'pending-id','status':'pending','model':model,
                                  'vendor':'Google','source_url':url}])
    for k,v in {'REVIEW_ACTION':'approve','CANDIDATE_ID':'pending-id','MODEL_NAME':model,
                'RELEASE_DATE':'2026-11-27','OFFICIAL_URL':url,'REVIEW_SUMMARY':'正式发布',
                'REVIEW_REASON':'新一代旗舰','DATE_NOTE':'官方日期'}.items():
        monkeypatch.setenv(k,v)
    with pytest.raises(ValueError, match='already exists'):
        app.review()
    assert [e['id'] for e in app.read('events.json')]==[legacy_uid]


@pytest.mark.parametrize('name', ['GPT-6 Cyber','GPT-6-Cyber'])
def test_openai_specialized_cyber_never_reopens_general_gpt6(name):
    title = name+': Advancing the frontier of aligned cybersecurity agents'
    vendor,model=app.identify(title,'OpenAI')
    assert vendor=='OpenAI' and model==name
    assert app.model_key(vendor,model)!=app.model_key(vendor,'GPT-6')
    assert app.classify({'title':title,'text':'New flagship available now.',
                         'raw_date':'2026-11-05','date_verified':True,'detail_verified':True},
                        {'vendor':'OpenAI','official':True},date(2026,11,29)) is None
