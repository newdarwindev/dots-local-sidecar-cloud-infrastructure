"""Render the macOS native diagnostics exporter split; never apply or send it."""
from copy import deepcopy

RICH = 'otlphttp/rich'
DIAGNOSTIC = 'otlphttp/mac_native_diagnostic_json'
PIPELINE = 'traces/native_diagnostic'


def render(config):
    """Return a detached candidate. Refuse unknown/conflicting route shapes."""
    if not isinstance(config, dict):
        raise ValueError('Expected a Collector object')
    try:
        exporters = config['exporters']
        pipelines = config['service']['pipelines']
        rich = exporters[RICH]
        route = pipelines[PIPELINE]['exporters']
        messages = pipelines['traces/native_messages']['exporters']
    except (KeyError, TypeError):
        raise ValueError('Expected separate native traces and message pipelines') from None
    if not isinstance(rich, dict) or not all(isinstance(items, list) for items in (route, messages)):
        raise ValueError('Unexpected exporter configuration')
    if RICH not in messages or DIAGNOSTIC in messages:
        raise ValueError('Message exporter differs from the approved topology')
    if any(not isinstance(item, dict) or not isinstance(item.get('exporters'), list)
           or (name != PIPELINE and DIAGNOSTIC in item['exporters'])
           for name, item in pipelines.items()):
        raise ValueError('Unexpected pipeline or diagnostic exporter sharing')
    legacy = route.count(RICH) == 1 and DIAGNOSTIC not in route
    configured = RICH not in route and route.count(DIAGNOSTIC) == 1
    target = {**rich, 'encoding': 'json'}
    if not (legacy or configured):
        raise ValueError('Unexpected diagnostics route')
    if (DIAGNOSTIC in exporters and exporters[DIAGNOSTIC] != target) or (
        configured and DIAGNOSTIC not in exporters
    ):
        raise ValueError('Conflicting or missing diagnostic exporter')
    result = deepcopy(config)
    result['exporters'][DIAGNOSTIC] = deepcopy(target)
    result['service']['pipelines'][PIPELINE]['exporters'] = [
        DIAGNOSTIC if name == RICH else name for name in route
    ]
    return result
