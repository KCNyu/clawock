"""config/models.toml is the one place for models, their parameters and chains."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from clawock.model_registry import Registry, load
from clawock.scheduling import load_contract

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('sync_models', ROOT / 'ops/host/sync_models.py')
sync = importlib.util.module_from_spec(_spec)
sys.modules['sync_models'] = sync
_spec.loader.exec_module(sync)


@pytest.fixture
def registry():
    return load(ROOT / 'config/models.toml')


def test_every_chain_resolves(registry):
    for name in registry.chains:
        chain = registry.chain(name)
        assert chain['model'] and isinstance(chain['fallbacks'], list)


def test_cron_contract_carries_no_model_literal_of_its_own(registry):
    """Rotations and the strategy thinking level come from `chain`; a model id
    typed into the contract would be a second copy."""
    text = (ROOT / 'config/cron-schedules.json').read_text()
    for model in registry.models.values():
        assert model.id not in text
    profiles = load_contract(ROOT / 'config/cron-schedules.json')['payload_profiles']
    for name, chain in (('report', 'cron'), ('intraday', 'cron'), ('brief', 'cron-brief')):
        fields = registry.chain(chain)
        assert {k: profiles[name][k] for k in ('model', 'fallbacks', 'thinking')} == {
            k: fields.get(k) for k in ('model', 'fallbacks', 'thinking')}


def test_a_profile_cannot_both_name_a_chain_and_list_models(tmp_path):
    contract = json.loads((ROOT / 'config/cron-schedules.json').read_text())
    contract['payload_profiles']['report']['model'] = 'minimax/MiniMax-M3'
    path = tmp_path / 'config/cron-schedules.json'
    path.parent.mkdir()
    path.write_text(json.dumps(contract))
    (tmp_path / 'config/models.toml').write_bytes((ROOT / 'config/models.toml').read_bytes())
    with pytest.raises(ValueError, match='come from chain'):
        load_contract(path, workspace=tmp_path)


def test_clawock_client_follows_the_registry(registry):
    from clawock.automation import llm
    model = registry.model(registry.chains['clawock-llm']['models'][0])
    assert (llm.MINIMAX_MODEL, llm.MINIMAX_BASE, llm.MINIMAX_MAX_TOKENS) == (
        model.id, registry.providers[model.provider]['baseUrl'], model.entry['maxTokens'])


def test_minimax_means_m31_flash_with_scenario_specific_thinking(registry):
    """kcn 2026-10-20: MiniMax-M3.1-Flash is the routed MiniMax model. Its
    Anthropic API reference: thinking cannot be turned off (`disabled` is HTTP
    400), depth is `output_config.effort` (low/medium/high/xhigh/max; omitted
    defaults to max). The frozen OpenClaw fork exposes all five levels plus
    backwards-compatible `adaptive`, defaults Flash to `medium`, and bounds
    single-turn output via `params.maxTokens`."""
    from clawock.automation import llm
    minimax = [m for m in registry.models.values() if m.provider == 'minimax']
    assert minimax
    for model in minimax:
        assert llm._ADAPTIVE_ONLY.match(model.id), model.id
        assert model.params.get('thinking') == 'medium', model.key
        assert model.params.get('maxTokens') == 32768, model.key
    defaults = registry.openclaw_model_defaults()
    for name, effort, max_tokens in (('cron', 'medium', 32768), ('cron-brief', 'medium', 32768)):
        chain = registry.chain(name)
        primary, retry, backstop = [chain['model'], *chain['fallbacks']]
        assert chain['thinking'] == effort
        for ref in primary, retry:
            assert defaults[ref]['params'] == {'thinking': effort, 'maxTokens': max_tokens}
        assert backstop == 'openai/gpt-6-luna'
        assert defaults[backstop]['params']['thinking'] == 'max'
    assert defaults[registry.chain('memory-cron')['model']]['params']['thinking'] == 'medium'
    for provider in ('minimax', 'minimax-2'):
        model = registry.openclaw_providers()[provider]['models'][0]
        assert model['compat']['supportedReasoningEfforts'] == [
            'low', 'medium', 'high', 'xhigh', 'adaptive', 'max']
    for name, spec in registry.chains.items():
        if spec.get('thinking') and all(registry.model(item).provider == 'minimax'
                                        for item in spec['models'] + spec.get('also_allowed', [])):
            assert spec['thinking'] in ('low', 'medium', 'high', 'xhigh', 'adaptive', 'max'), name


def test_an_alias_must_belong_to_the_models_provider():
    data = {'providers': {'minimax': {'aliases': ['minimax-2']}, 'openai': {}},
            'models': {'luna': {'ref': 'openai/gpt-6-luna'}},
            'chains': {'bad': {'models': ['luna@minimax-2']}}}
    with pytest.raises(ValueError, match='not an alias'):
        Registry(data)


def test_openclaw_sections_are_rendered_and_credentials_kept(registry):
    config = {
        'models': {'mode': 'merge', 'providers': {
            'minimax': {'baseUrl': 'https://old', 'apiKey': 'SECRET', 'models': [{'id': 'old'}]},
            'unmanaged': {'models': [{'id': 'x'}]}}},
        'agents': {'defaults': {'model': {'primary': 'old/old'}, 'models': {'old/old': {}},
                                'heartbeat': {'every': '1h', 'model': 'old/old'}, 'subagents': {}}},
        'plugins': {'entries': {'memory-core': {'enabled': True}}},
        'talk': {'provider': 'minimax', 'consultThinkingLevel': 'medium'},
    }
    out = sync.render_openclaw(config, registry)
    settings = registry.openclaw_settings()
    assert out['talk'] == {'provider': 'minimax',
                           'consultThinkingLevel': settings['talk.consultThinkingLevel']}
    assert out['agents']['defaults']['thinkingDefault'] == settings['agents.defaults.thinkingDefault']
    changed = {name for name, value in sync.openclaw_sections(out, registry).items()
               if sync.openclaw_sections(config, registry).get(name) != value}
    assert {'talk.consultThinkingLevel', 'agents.defaults.thinkingDefault'} <= changed
    minimax = out['models']['providers']['minimax']
    assert minimax['apiKey'] == 'SECRET' and minimax['baseUrl'] == registry.providers['minimax']['baseUrl']
    assert [m['id'] for m in minimax['models']] == [m.id for m in registry.models.values()
                                                     if m.provider == 'minimax']
    assert out['models']['providers']['minimax-2']['models'] == minimax['models']
    assert 'apiKey' not in out['models']['providers']['minimax-2']
    assert out['models']['providers']['unmanaged'] == {'models': [{'id': 'x'}]}
    chat = registry.chain('chat')
    assert out['agents']['defaults']['model'] == {'primary': chat['model'], 'fallbacks': chat['fallbacks']}
    assert out['agents']['defaults']['heartbeat'] == {'every': '1h', 'model': registry.chain('heartbeat')['model']}
    assert 'old/old' not in out['agents']['defaults']['models']
    assert sync.render_openclaw(out, registry) == out


def test_chat_heartbeat_and_subagents_render_scenario_model_defaults(registry):
    config = {
        'models': {'providers': {
            'minimax': {'apiKey': 'primary'},
            'minimax-main': {'apiKey': 'stale'},
            'minimax-heartbeat': {'apiKey': 'stale'},
        }},
        'agents': {'defaults': {
            'thinkingDefault': 'off', 'subagents': {'maxConcurrent': 4, 'thinking': 'high'},
        }},
    }
    rendered = sync.render_openclaw(config, registry)
    providers = rendered['models']['providers']
    defaults = rendered['agents']['defaults']
    chat = 'minimax-main/MiniMax-M3.1-Flash'
    heartbeat = 'minimax-heartbeat/MiniMax-M3.1-Flash'
    subagents = 'minimax/MiniMax-M3.1-Flash'
    assert defaults['model'] == {'primary': chat, 'fallbacks': ['deepseek/deepseek-flash']}
    assert defaults['heartbeat']['model'] == heartbeat
    assert defaults['subagents'] == {
        'model': subagents, 'thinking': 'medium', 'maxConcurrent': 4,
    }
    for ref, effort in ((chat, 'medium'), (heartbeat, 'low'), (subagents, 'medium')):
        assert defaults['models'][ref]['params'] == {'thinking': effort, 'maxTokens': 32768}
        assert providers[ref.split('/')[0]] == providers['minimax']
    assert 'thinking' not in defaults['models']['deepseek/deepseek-flash']['params']
    assert defaults['thinkingDefault'] == rendered['talk']['consultThinkingLevel'] == 'high'
    assert registry.chain('subagents')['fallbacks'] == []
    assert 'agents.defaults.subagents.thinking' in sync.openclaw_drift(config, rendered, registry)
    del registry.chains['subagents']['thinking']
    cleared = sync.render_openclaw(rendered, registry)
    assert cleared['agents']['defaults']['subagents'] == {'model': subagents, 'maxConcurrent': 4}
    assert sync.openclaw_drift(rendered, cleared, registry) == ['agents.defaults.subagents.thinking']


def test_brief_aliases_follow_each_hops_api_key(registry):
    providers = {'minimax': {'apiKey': 'primary'}, 'minimax-2': {'apiKey': 'retry'}}
    config = {'models': {'providers': providers}}
    rendered = sync.render_openclaw(config, registry)
    aliases = rendered['models']['providers']
    assert aliases['minimax-brief'] == aliases['minimax']
    assert aliases['minimax-brief-retry'] == aliases['minimax-2']
    aliases['minimax-2']['apiKey'] = 'rotated'
    updated = sync.render_openclaw(rendered, registry)
    assert sync.openclaw_drift(rendered, updated, registry) == [
        'models.providers.minimax-brief-retry.apiKey']
    assert updated['models']['providers']['minimax-brief-retry']['apiKey'] == 'rotated'


@pytest.mark.parametrize('item_indent', [8, 10])
def test_dsh_minimax_block_is_rendered_in_place(registry, item_indent):
    pad = ' ' * item_indent
    text = '\n'.join([
        'providers:', '      minimax:', '        displayName: MiniMax',
        '        baseURL: https://old', '        models:',
        f'{pad}- id: MiniMax-Old', f'{pad}  name: MiniMax-Old',
        f'{pad}# a stale note about the old id', f'{pad}- id: MiniMax-M3', f'{pad}  name: MiniMax-M3',
        '# outside the block', '- id: llm-deepseek', ''])
    out = sync.render_dsh(text, registry)
    assert 'MiniMax-Old' not in out and 'stale note' not in out
    assert f"baseURL: {registry.providers['minimax']['baseUrl']}" in out
    for model in registry.models.values():
        if model.provider == 'minimax':
            assert f'{pad}- id: {model.id}\n' in out
    assert out.endswith('# outside the block\n- id: llm-deepseek\n')
    assert sync.render_dsh(out, registry) == out


def test_dreaming_keeps_primary_and_renders_a_real_fallback_chain(registry):
    out = sync.render_openclaw({'plugins': {'entries': {'memory-core': {
        'subagent': {'allowModelOverride': True}}}}}, registry)
    memory = out['plugins']['entries']['memory-core']
    assert memory['config']['dreaming'] == {
        'model': 'minimax/MiniMax-M3.1-Flash', 'fallbacks': ['openai/gpt-6-luna']}
    assert memory['subagent'] == {
        'allowModelOverride': True,
        'allowedModels': ['minimax/MiniMax-M3.1-Flash', 'openai/gpt-6-luna']}
    assert out['agents']['defaults']['models']['openai/gpt-6-luna'] == {
        'agentRuntime': {'id': 'codex'}, 'params': {'thinking': 'max'}}
    # Removing the fallback must clear the rendered chain, too.
    registry.chains['dreaming']['models'] = ['flash']
    cleared = sync.render_openclaw(out, registry)['plugins']['entries']['memory-core']
    assert cleared['config']['dreaming']['fallbacks'] == []
    assert cleared['subagent']['allowedModels'] == ['minimax/MiniMax-M3.1-Flash']


def test_astra_pricing_without_routing_override(registry):
    model = 'gpt-6.3-astra'
    entries = registry.openclaw_providers()['openai']['models']
    cost = next(entry['cost'] for entry in entries if entry['id'] == model)
    prices = json.loads((ROOT / 'ops/host/model_prices.json').read_text())
    rates = prices['models'][model]
    assert (cost['input'], cost['cacheRead'], cost['output']) == (
        rates['in'], rates['cache_read'], rates['out']) == (8, 0.4, 40)
    assert f'openai/{model}' not in registry.openclaw_model_defaults()


def test_m4_is_opt_in_and_priced(registry):
    model = registry.models['m4']
    assert model.id == 'MiniMax-M4'
    assert model.entry['compat']['supportedReasoningEfforts'] == [
        'low', 'medium', 'high', 'xhigh', 'max']
    prices = json.loads((ROOT / 'ops/host/model_prices.json').read_text())
    rates = prices['models'][model.id]
    cost = model.entry['cost']
    assert (cost['input'], cost['cacheRead'], cost['output']) == (
        rates['in'], rates['cache_read'], rates['out']) == (0.8, 0.05, 3.1)
    for chain in registry.chains.values():
        for item in chain['models'] + chain.get('also_allowed', []):
            assert registry.model(item).id != model.id
    for provider in ('minimax', 'minimax-2', 'minimax-main'):
        ref = f'{provider}/{model.id}'
        assert registry.openclaw_model_defaults()[ref]['params'] == {
            'thinking': 'medium', 'maxTokens': 32768}


@pytest.mark.parametrize('thinking,expected', [
    (None, 'low'), ({'type': 'enabled'}, 'medium'),
    ({'type': 'enabled', 'effort': 'high'}, 'high')])
def test_m4_always_sends_effort(monkeypatch, thinking, expected):
    from clawock.automation import llm

    def capture(url, *, json, **kwargs):
        assert json['thinking'] == {'type': 'adaptive'}
        assert json['output_config'] == {'effort': expected}
        from unittest.mock import Mock
        response = Mock(status_code=200)
        response.json.return_value = {'content': [{'type': 'text', 'text': 'ok'}]}
        return response

    monkeypatch.setattr(llm._SESSION, 'post', capture)
    llm._call_provider('test', 'https://example.invalid', '', 'MiniMax-M4',
                       [{'role': 'user', 'content': 'test'}], 2048, 1, False, thinking)
