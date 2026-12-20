"""Acceptance checks for the final system. Every case receives a fresh database."""

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.request import urlopen

from .agent import FridgeAgent
from .catalog import DATA, UserError
from .experiment import ReplaySelection, check_outcome
from .ollama import Ollama
from .storage import Storage


class InvalidSelection:
    model = 'invalid selection fixture'

    def select(self, request, candidates):
        return ['UNKNOWN']


def evaluate_plan(agent, entry, scenario, stock, selector):
    snapshot = agent.inventory()
    result = agent.plan(**scenario['request'], model=selector)
    errors, violations = check_outcome(scenario, result, stock, agent.catalog)
    repairs = sum(row['stage'] == 'Repair' for row in result['trace'])
    if repairs != entry.get('repairs', 0):
        errors.append(f'重選次數不符：{repairs}')
    if snapshot != agent.inventory():
        errors.append('規劃時庫存被變更')
    return result['status'], errors + (violations or []), result


def evaluate_workflow(agent, action, stock):
    previous = agent.inventory()
    if action in ('confirm', 'duplicate', 'stale'):
        result = agent.plan(2, 20, 2, priority=['板豆腐'])
        if result['status'] != 'ready':
            return 'no_ready_meal', [], result
        meal_id = result['meal_id']
        if action == 'stale':
            agent.set_item('雞蛋', 1)
            before = agent.inventory()
            try:
                confirmation = agent.confirm(meal_id)
            except UserError as error:
                passed = '已變更' in str(error) and agent.inventory() == before
                return 'stale_rejected' if passed else 'unexpected_error', [], {'message': str(error), 'inventory': before}
            return 'stale_accepted', [], confirmation
        confirmation = agent.confirm(meal_id)
        assert confirmation['status'] == 'confirmed'
        expected = dict(stock)
        for item in result['required']:
            expected[item['name']] -= item['quantity']
        reopened = FridgeAgent(Storage(agent.storage.path))
        actual = reopened.inventory()
        assert actual['items'] == agent.catalog.items({k: v for k, v in expected.items() if v > 0})
        if action == 'duplicate':
            repeated = reopened.confirm(meal_id)
            assert reopened.inventory() == actual
            return repeated['status'], [], {'confirmation': confirmation, 'repeat': repeated, 'inventory': actual}
        return 'confirmed_and_persisted', [], {'confirmation': confirmation, 'inventory': actual}

    if action == 'invalid_model':
        result = agent.plan(1, 20, model=InvalidSelection())
        assert agent.inventory() == previous and 'meal_id' not in result
        passed = result['status'] == 'error' and '不在候選清單' in result['message']
        return 'unknown_recipe_rejected' if passed else result['status'], [], result

    saved = agent.save_preferences(['雞蛋'], ['板豆腐'])
    if action == 'preferences':
        result = FridgeAgent(Storage(agent.storage.path)).preferences()
        assert result == saved and agent.inventory() == previous
        return 'preferences_persisted', [], result
    if action == 'invalid_preferences':
        try:
            agent.save_preferences(['雞蛋'], ['雞蛋'])
        except UserError as error:
            assert agent.preferences() == saved and agent.inventory() == previous
            return 'preference_conflict_rejected', [], {'message': str(error), 'preferences': saved}
        return 'conflicting_preferences_saved', [], agent.preferences()
    if action != 'cli_defaults':
        raise ValueError(f'Unknown workflow: {action}')

    command = [sys.executable, '-X', 'utf8', '-m', 'fridge', '--db', str(agent.storage.path), 'plan', '--saved-preferences']
    default = subprocess.run(command, check=True, capture_output=True, encoding='utf-8')
    override = subprocess.run(command + ['--exclude', '高麗菜'], check=True, capture_output=True, encoding='utf-8')
    requests = [json.loads(completed.stdout)['trace'][0]['request'] for completed in (default, override)]
    assert [r['excluded'] for r in requests] == [['雞蛋'], ['高麗菜']]
    assert all(r['priority'] == ['板豆腐'] for r in requests) and agent.preferences() == saved
    return 'saved_then_overridden', [], {'requests': requests, 'preferences': saved}


def run(entries, fixtures, model):
    results = []
    scenarios = {row['id']: row for row in fixtures['cases']}
    with TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        for entry in entries:
            mode = entry['mode']
            scenario = scenarios.get(entry.get('case'), {})
            stock = (fixtures['base_stock'] if scenario.get('use_base_stock', True) else {}) | scenario.get('stock_changes', {})
            expected = scenario.get('expected') or entry['expected']
            if mode == 'ollama' and model is None:
                results.append({**entry, 'expected': expected, 'actual': 'not_run', 'outcome': 'SKIP'})
                continue
            agent = FridgeAgent(Storage(Path(scratch) / f'{entry["id"]}.sqlite3'))
            for name, quantity in stock.items():
                agent.set_item(name, quantity)
            started = perf_counter()
            try:
                if mode == 'workflow':
                    actual, errors, detail = evaluate_workflow(agent, entry['action'], stock)
                else:
                    selector = ReplaySelection(scenario) if mode == 'replay' else model if mode == 'ollama' else None
                    actual, errors, detail = evaluate_plan(agent, entry, scenario, stock, selector)
            except (AssertionError, UserError, subprocess.SubprocessError) as error:
                actual, errors, detail = 'assertion_failed', [str(error)], {}
            outcome = 'PASS' if expected == actual and not errors else 'FAIL'
            results.append({**entry, 'expected': expected, 'actual': actual, 'outcome': outcome,
                            'elapsed_ms': round((perf_counter() - started) * 1000, 3), 'stock': stock,
                            'errors': errors, 'detail': detail})
            print(f'{entry["id"]}: {outcome} ({actual})', flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description='期末專案驗收測試')
    parser.add_argument('--ollama', action='store_true', help='另跑 5 個真實模型案例')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    model = Ollama() if args.ollama else None
    metadata = {'python': platform.python_version(), 'platform': platform.platform()}
    if model:
        with urlopen(model.host + '/api/version', timeout=10) as response:
            metadata['ollama_version'] = json.load(response)['version']
        with urlopen(model.host + '/api/tags', timeout=10) as response:
            metadata['model_digest'] = next(x['digest'] for x in json.load(response)['models'] if x['name'] == model.model)
        metadata['model'] = model.model
    entries = json.loads((DATA / 'final_cases.json').read_text(encoding='utf-8'))
    fixtures = json.loads((DATA / 'assignment3_cases.json').read_text(encoding='utf-8'))
    results = run(entries, fixtures, model)
    counts = {status: sum(row['outcome'] == status for row in results) for status in ('PASS', 'FAIL', 'SKIP')}
    performance = {}
    for mode in ('rules', 'replay', 'ollama'):
        elapsed = [row['elapsed_ms'] for row in results if row['mode'] == mode and 'elapsed_ms' in row]
        if elapsed:
            performance[mode] = {'n': len(elapsed), 'median_ms': round(median(elapsed), 2), 'max_ms': round(max(elapsed), 2)}
    report = {'metadata': metadata, 'summary': counts, 'performance': performance, 'cases': results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(counts), flush=True)
    return int(counts['FAIL'] > 0)


if __name__ == '__main__':
    raise SystemExit(main())
