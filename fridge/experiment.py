"""Paired assignment 3 experiment using fixed scenarios and an isolated database per run."""

import argparse
from collections import Counter
import json
from pathlib import Path
import platform
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.request import urlopen

from .agent import FridgeAgent
from .catalog import DATA
from .ollama import Ollama
from .storage import Storage


class ReplaySelection:
    model = 'controlled replay'

    def __init__(self, case):
        self.case = case

    def select(self, request, candidates):
        forced = self.case.get('first_ids')
        if forced is None:
            return candidates[0]['recipe_ids']
        selected = next((c for c in candidates if c['recipe_ids'] == forced), None)
        if selected is None:
            raise AssertionError(f'{self.case["id"]}: controlled response is not a legal candidate')
        if self.case['category'] == '缺料可修正':
            assert selected['missing'] and any(not c['missing'] for c in candidates), self.case['id']
        return forced


def check_outcome(case, result, stock, catalog):
    """Check returned menus independently of the controller's validator."""
    errors = []
    status = result['status']
    if status != case['expected']:
        errors.append(f'預期 {case["expected"]}，實際 {status}')
    if status not in ('ready', 'shopping_needed'):
        if 'meal_id' in result:
            errors.append('不可行結果含可確認菜單')
        return errors, None

    request = case['request']
    ids = result['recipe_ids']
    violations = []
    if len(ids) != request['dishes'] or len(set(ids)) != len(ids) or set(ids) - catalog.recipes.keys():
        return errors, ['菜數或食譜 ID 不符']
    items = Counter()
    time = 0
    for key in ids:
        recipe = catalog.recipes[key]
        time += recipe['minutes']
        for name, qty, _ in recipe['items']:
            items[name] += qty * request['servings']
    missing = {name: amount - stock.get(name, 0) for name, amount in items.items() if amount > stock.get(name, 0)}
    if time != result['minutes'] or time > request['minutes'] or result['servings'] != request['servings']:
        violations.append('人數或時間不符')
    if set(items).intersection(request.get('excluded', [])):
        violations.append('包含排除食材')
    if result['required'] != catalog.items(items) or result['missing'] != catalog.items(missing):
        violations.append('用量或缺料不符')
    if status == 'ready' and (missing or not result.get('meal_id')):
        violations.append('庫存不足或缺少確認 ID')
    if status == 'shopping_needed' and (not request.get('shopping') or not missing or 'meal_id' in result):
        violations.append('採買回覆或扣庫存權限不符')
    return errors, violations


def summarize(rows):
    output = {}
    for version in ('before', 'after'):
        group = [r for r in rows if r['version'] == version]
        menus = [r for r in group if r['violations'] is not None]
        output[version] = {
            'runs': len(group), 'passed': sum(r['passed'] for r in group),
            'menus': len(menus), 'violating_menus': sum(bool(r['violations']) for r in menus),
            'latency_median_ms': round(median(r['elapsed_ms'] for r in group), 2),
            'selection_calls': sum(r['selection_calls'] for r in group),
            'validation_calls': sum(r['validation_calls'] for r in group),
            'repairs': sum(r['repairs'] for r in group),
        }
    pairs = {(r['trial'], r['case']): r['passed'] for r in rows if r['version'] == 'before'}
    output['recovered'] = sum(not pairs[(r['trial'], r['case'])] and r['passed'] for r in rows if r['version'] == 'after')
    output['regressions'] = sum(pairs[(r['trial'], r['case'])] and not r['passed'] for r in rows if r['version'] == 'after')
    return output


def run(dataset, repeats, model=None):
    rows = []
    with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        for trial in range(1, repeats + 1):
            for index, case in enumerate(dataset['cases']):
                stock = (dataset['base_stock'] if case.get('use_base_stock', True) else {}) | case.get('stock_changes', {})
                selector = model if model is not None else ReplaySelection(case)
                versions = ('before', 'after') if (trial + index) % 2 else ('after', 'before')
                for version in versions:
                    agent = FridgeAgent(Storage(Path(temp) / f'{trial}-{case["id"]}-{version}.sqlite3'))
                    for name, quantity in stock.items():
                        agent.set_item(name, quantity)
                    snapshot = agent.inventory()
                    start = perf_counter()
                    result = agent.plan(**case['request'], model=selector, repair_shortages=(version == 'after'))
                    elapsed = (perf_counter() - start) * 1000
                    errors, violations = check_outcome(case, result, stock, agent.catalog)
                    if agent.inventory() != snapshot:
                        errors.append('規劃時改動了庫存')
                    events = Counter(event['stage'] for event in result['trace'])
                    validations = sum(e.get('tool') == 'validate_meal' and e['stage'] == 'Tool Call' for e in result['trace'])
                    rows.append({'trial': trial, 'case': case['id'], 'category': case['category'], 'version': version,
                                 'expected': case['expected'], 'passed': not errors and not violations,
                                 'errors': errors, 'violations': violations, 'elapsed_ms': round(elapsed, 3),
                                 'selection_calls': events['Model Call'], 'validation_calls': validations,
                                 'repairs': events['Repair'], 'result': result})
            print(f'第 {trial}/{repeats} 輪完成，共 {len(rows)} 次規劃', flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description='作業 3 改進前後比較')
    parser.add_argument('--dataset', type=Path, default=DATA / 'assignment3_cases.json')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--ollama', action='store_true', help='使用真實 Ollama，省略則重播受控的首選')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    dataset = json.loads(args.dataset.read_text(encoding='utf-8'))
    model = Ollama() if args.ollama else None
    metadata = {'environment': platform.platform(), 'python': platform.python_version(),
                'mode': 'live_ollama' if model else 'controlled_replay', 'case_count': len(dataset['cases']),
                'repeats': args.repeats}
    if model:
        metadata.update(model=model.model, temperature=0)
        with urlopen(model.host + '/api/version', timeout=10) as response:
            metadata['ollama'] = json.load(response)['version']
        with urlopen(model.host + '/api/tags', timeout=10) as response:
            models = json.load(response)['models']
        found = next((item for item in models if item['name'] == model.model), None)
        if not found:
            parser.error(f'指定模型尚未下載：{model.model}')
        metadata['model_digest'] = found['digest']
        # Warm up outside timed runs so one variant does not pay the cold-start cost.
        fixture = {'recipe_ids': ['R01'], 'names': ['豆腐炒蛋'], 'missing': [], 'minutes': 10, 'uses_priority': []}
        model.select({'servings': 1, 'dishes': 1, 'minutes': 20}, [fixture])
    rows = run(dataset, args.repeats, model)
    summary = summarize(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'metadata': metadata, 'summary': summary, 'runs': rows}, ensure_ascii=False,
                                     indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
