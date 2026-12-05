from datetime import date

import calendar_service as app


def test_qwen4_open_weights_does_not_inherit_series_rejection(monkeypatch):
    sources = {s['id']: s for s in app.read('sources.json')}
    source = sources['qwen4-release-log']
    assert sources['qwen-release-log']['page_url'].endswith('/Qwen3.8')
    # QwenLM/Qwen4 commit a2d8b7b6ebc9500b13725877f2cefacae5e72e25.
    readme = (
        '## News\n- 2026-12-04: Qwen4-35B-A3B is now available on '
        '[Hugging Face Hub](https://huggingface.co/collections/Qwen/qwen4) and '
        '[ModelScope](https://www.modelscope.cn/collections/Qwen/Qwen4). Read more on the model card.'
    )
    monkeypatch.setattr(app, 'fetch', lambda _: (readme, source['url']))
    row, = app.discover(source)
    result = app.classify(row, source, date(2026, 12, 5))
    assert result['model'] == 'Qwen4-35B-A3B'
    assert result['release_date'] == '2026-12-04'
    assert result['published_at'] is None
    assert result['date_verified']
    assert result['status'] == 'pending'
    vendor = source['vendor']
    rejected = app.model_key(vendor, 'Qwen 4')
    new_key = app.model_key(vendor, result['model'])
    assert rejected != new_key
    assert new_key != app.model_key(vendor, 'Qwen4-Max')


def test_qwen_existing_exact_names_still_resolve():
    for model in ('Qwen4', 'Qwen4-Max', 'Qwen4-Max-Preview', 'Qwen3.8-Flash-Next'):
        assert app.identify('We release ' + model)[1] == model
